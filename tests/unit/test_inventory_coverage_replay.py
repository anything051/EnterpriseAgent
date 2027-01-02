"""EA-104: offline full coverage-failure requery rehearsal across SKUs.

One analyst runs one thread through the real AppTest workbench form and the
in-process FastAPI routes (bearer auth, thread ownership, session store,
SQLite memory store and LangGraph graph; only the model planner, business
tools, RAG boundary and Redis limiter are synthetic). No report payload is
preloaded and no comparison or pending calculation is replaced. The four
manual submissions are:

1. 2026-06-02 South China B200 overview (completed).
2. 2026-06-02 South China C300 overview (completed).
3. 2026-06-02 South China A100 overview with two persistent inventory
   timeouts (partial, sales and policy retained, zero inventory evidence).
4. The same A100 scope manually resubmitted after recovery (fresh completed
   run, not a resume).

The rehearsal then loads visible memory once, locates the old A100 partial
report through its episodic card, checks the read-only requery notice and the
same-scope history position guide against the actual run options, and selects
the later A100 completed record from the history list to review the full
three-product table. Lookback requests, reports, tool counts and memory
snapshots are compared before and after; test forensics use the in-process
client directly and are kept out of the UI request log.
"""

from __future__ import annotations

import copy
import json
from hashlib import sha256
import re

from fastapi.testclient import TestClient
import httpx
import pytest

from enterprise_rag.apps.enterprise_agent import ui as workbench_ui
from enterprise_rag.apps.enterprise_agent.contracts import InventoryData, SalesData
from enterprise_rag.apps.enterprise_agent.tools import content_digest

from test_comparison_memory_replay import (
    COMPLETED_STATUS,
    PARTIAL_INVENTORY_STATUS,
    _memory_card,
)
from test_comparison_rehearsal import (
    _comparison_box,
    _select_record,
    _submit,
    _threshold_payload,
)
from test_comparison_source_navigation import _current_run_value
from test_demo_rehearsal import (
    POLICY_PASSAGE,
    SALES_SECOND_TEXT,
    SNAPSHOT,
    _inventory_items,
    _memory_api,
    _work_snapshot,
)
from test_inventory_snapshot_comparison import (
    _comparison_text,
    _expected_row,
    _scope_text,
    _table_rows,
)
from test_memory_report_status import (
    _click_card_locate,
    _expected_window,
    _window_requests,
)
from test_requery_comparison import (
    FAILURE_AUDIT_TEXT,
    PARTIAL_STATUS,
    RequeryHarness,
    _open_analyst,
    _runs,
)
from test_workbench_api import (
    ANALYST_TOKEN,
    _FakeRedisFactory,
    _all_text,
    _click,
    _json_objects,
)
from test_workbench_scenarios import (
    _all_json_objects,
    _block_text,
    _call_entry_block,
    _section_blocks,
    _select_index,
)

SOUTH_DAY = "2026-06-02"
SOUTH_REGION = "华南"
A100_SKU_CAPTION = "库存查询商品：A100 · 仅表示请求范围，不代表销售归属或取数成功"
B200_SKU_CAPTION = "库存查询商品：B200 · 仅表示请求范围，不代表销售归属或取数成功"
SALES_CONSISTENT = "销售汇总一致（1 笔订单、6 件、销售额 ¥480.00）"
B200_BRIEF_SOURCE_RE = re.compile(
    r"低于项（按固定顺序）：B200（差额 -3，来源第 (\d+) 条）。"
)


def _question(sku: str) -> str:
    return f"核对 2026-06-02 华南销售与 {sku} 库存，并引用盘点差异制度。"


def _signed(value: int) -> str:
    return f"{value:+d}" if value else "0"


def _threshold_brief_text(app) -> str:
    return "\n".join(
        str(caption.value) for caption in app.caption
        if "低于安全库存归纳" in str(caption.value)
        or "归纳边界" in str(caption.value)
    )


def _report_key_hash(thread_id: str, run_id: str) -> str:
    return sha256(f"{thread_id}:{run_id}|{run_id}".encode("utf-8")).hexdigest()[:16]


def _assert_single_read_window(harness, before_http: int, thread_id: str) -> None:
    requests = _window_requests(harness, before_http)
    assert requests == _expected_window(thread_id)
    for method, path in _expected_window(thread_id):
        assert requests.count((method, path)) == 1


def _seed_inventory(sku: str) -> dict:
    """Derive expected thresholds independently from the fixed seed file."""
    item = _inventory_items()[sku]
    available = max(item["on_hand"] - item["reserved"], 0)
    difference = available - item["safety_stock"]
    comparison = "低于" if difference < 0 else "高于" if difference > 0 else "等于"
    if difference == 0:
        relation_text = "等于安全库存"
    else:
        relation_text = f"{comparison}安全库存 {abs(difference)}"
    return {
        "data": {
            "sku": sku,
            "snapshot": SNAPSHOT,
            "on_hand": item["on_hand"],
            "reserved": item["reserved"],
            "safety_stock": item["safety_stock"],
        },
        "available": available,
        "safety_stock": item["safety_stock"],
        "difference": difference,
        "comparison": comparison,
        "threshold_summary": {
            "SKU": sku,
            "固定快照": SNAPSHOT,
            "可用量": available,
            "安全库存": item["safety_stock"],
            "安全库存差额（可用量−安全库存）": difference,
            "阈值对比": comparison,
        },
        "caption": (
            f"安全库存对比：{sku} · 可用量 {available} · "
            f"安全库存 {item['safety_stock']} · {relation_text} · 固定快照 {SNAPSHOT}"
        ),
        "stock_text": (
            f"{sku} 在库 {item['on_hand']} 件，预留 {item['reserved']} 件，"
            f"可用 {available} 件，安全库存 {item['safety_stock']} 件。"
        ),
    }


def _expected_row_for(sku: str, seed: dict, positions: list[int]) -> dict:
    return _expected_row(
        sku,
        seed["available"],
        seed["safety_stock"],
        _signed(seed["difference"]),
        f"{seed['comparison']}安全库存",
        positions,
    )


def _block_json_objects(block) -> list[dict]:
    """Parse only the JSON rendered inside one visible block subtree."""
    objects = []
    for element in getattr(block, "json", []):
        value = element.value
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except ValueError:
                continue
        if isinstance(value, dict):
            objects.append(value)
    return objects


def _assert_b200_inventory_payloads(payloads: list[dict]) -> None:
    """Require non-empty B200 inventory evidence and reject sales/other SKUs."""
    assert payloads
    for payload in payloads:
        assert "查询" not in payload
        assert "查询参数" not in payload
        assert payload.get("接口") == "/inventory/B200"
        business = payload.get("业务数据")
        assert isinstance(business, dict)
        assert business["商品"] == "B200"
        assert business["快照"] == SNAPSHOT
        on_hand = business["在库"]
        reserved = business["预留"]
        safety_stock = business["安全库存"]
        assert (on_hand, reserved, safety_stock) == (7, 2, 8)
        available = on_hand - reserved
        difference = available - safety_stock
        assert (available, difference) == (5, -3)
        assert business["可用量"] == available
        assert business["安全库存对比"] == {
            "SKU": "B200",
            "固定快照": SNAPSHOT,
            "可用量": available,
            "安全库存": safety_stock,
            "安全库存差额（可用量−安全库存）": difference,
            "阈值对比": "低于",
        }
        assert "订单数" not in business and "销售件数" not in business
        serialized = json.dumps(payload, ensure_ascii=False)
        assert "daily_sales_v1" not in serialized
        assert "A100" not in serialized and "C300" not in serialized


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


def test_apptest_inventory_coverage_failure_requery_replay(harness):
    app = _open_analyst(harness)
    thread_id = next(box for box in app.selectbox if box.label == "当前会话").value
    assert harness.tools.inventory_timeout is False
    seeds = {sku: _seed_inventory(sku) for sku in ("A100", "B200", "C300")}
    assert {seed["data"]["snapshot"] for seed in seeds.values()} == {SNAPSHOT}

    # Round 1: B200 overview completes.
    tools_before = len(harness.tools.calls)
    _submit(
        app, kind="overview", day=SOUTH_DAY, region=SOUTH_REGION,
        sku="B200", question=_question("B200"),
    )
    assert not app.exception and not app.error
    run_b200 = harness.requests("PUT")[0]["path"].split("/")[5]
    assert _current_run_value(app) == run_b200
    first_text = _all_text(app)
    assert SALES_SECOND_TEXT in first_text
    assert seeds["B200"]["stock_text"] in first_text
    assert seeds["B200"]["caption"] in first_text
    assert _threshold_payload(app, "B200") == seeds["B200"]["threshold_summary"]
    assert len(harness.tools.calls) - tools_before == 3

    # Round 2: C300 overview completes in the same thread.
    tools_before = len(harness.tools.calls)
    _submit(
        app, kind="overview", day=SOUTH_DAY, region=SOUTH_REGION,
        sku="C300", question=_question("C300"),
    )
    assert not app.exception and not app.error
    run_c300 = harness.requests("PUT")[1]["path"].split("/")[5]
    assert _current_run_value(app) == run_c300
    second_text = _all_text(app)
    assert SALES_SECOND_TEXT in second_text
    assert seeds["C300"]["stock_text"] in second_text
    assert seeds["C300"]["caption"] in second_text
    assert _threshold_payload(app, "C300") == seeds["C300"]["threshold_summary"]
    assert len(harness.tools.calls) - tools_before == 3

    # Round 3: A100 inventory times out twice -> partial report without stock.
    harness.tools.inventory_timeout = True
    tools_before = len(harness.tools.calls)
    _submit(
        app, kind="overview", day=SOUTH_DAY, region=SOUTH_REGION,
        sku="A100", question=_question("A100"),
    )
    assert not app.exception and not app.error
    run_a100_partial = harness.requests("PUT")[2]["path"].split("/")[5]
    assert len({run_b200, run_c300, run_a100_partial}) == 3
    assert _current_run_value(app) == run_a100_partial
    round3_tools = harness.tools.calls[tools_before:]
    assert [name for name, _ in round3_tools] == [
        "sales_summary", "inventory_status", "inventory_status", "warehouse_policy",
    ]
    assert [
        params.get("sku")
        for name, params in round3_tools if name == "inventory_status"
    ] == ["A100", "A100"]
    partial_text = _all_text(app)
    assert PARTIAL_STATUS in partial_text
    assert FAILURE_AUDIT_TEXT in partial_text
    assert "缺少依据：库存快照" in partial_text
    assert SALES_SECOND_TEXT in partial_text
    assert POLICY_PASSAGE in partial_text
    assert seeds["A100"]["stock_text"] not in partial_text
    assert seeds["A100"]["caption"] not in partial_text
    assert "安全库存对比" not in partial_text
    assert _threshold_payload(app, "A100") is None
    notice_a100 = workbench_ui.INVENTORY_REQUERY_NOTICE_TEMPLATE.format(
        day=SOUTH_DAY, region=SOUTH_REGION, sku="A100",
    )
    assert [str(caption.value) for caption in app.caption].count(notice_a100) == 1
    assert "同范围记录提示" not in partial_text

    # Round 3 lookback: reselect a trusted overview and check 2/3 coverage.
    baseline_after_three = _work_snapshot(harness)
    before_http = len(harness.http_log)
    _select_record(app, run_b200)
    assert not app.exception and not app.error
    assert _window_requests(harness, before_http) == _expected_window(thread_id)
    assert _current_run_value(app) == run_b200
    assert _work_snapshot(harness) == baseline_after_three
    window_three = _runs(harness, thread_id)
    assert {row["run_id"] for row in window_three} == {
        run_b200, run_c300, run_a100_partial,
    }
    positions_three = {
        row["run_id"]: index + 1 for index, row in enumerate(window_three)
    }
    box = next(box for box in app.selectbox if box.label == "会话记录")
    assert box.options == [
        workbench_ui._thread_run_label(row, window_three) for row in window_three
    ]
    assert _table_rows(app) == [
        _expected_row_for("B200", seeds["B200"], [positions_three[run_b200]]),
        _expected_row_for("C300", seeds["C300"], [positions_three[run_c300]]),
    ]
    scope_three = _scope_text(app)
    assert "共 3 种商品，其中有可信报告的 2 种" in scope_three
    assert "缺少可信报告的商品：A100。" in scope_three
    assert (
        "未通过核验的记录（未纳入对照；本轮未筛选会话记录列表，从 1 起）："
        f"A100（第 {positions_three[run_a100_partial]} 条：该次库存连续超时）。"
    ) in scope_three
    assert "未纳入不等于零库存" in scope_three
    brief_three = _threshold_brief_text(app)
    assert "低于项数/已核验商品数 = 1/2" in brief_three
    assert (
        "低于项（按固定顺序）：B200（差额 -3，来源第 "
        f"{positions_three[run_b200]} 条）。"
    ) in brief_three
    assert (
        "未核验商品不参与本归纳（缺少可信报告：A100），不推断其达标。"
    ) in brief_three
    assert "A100（差额" not in brief_three
    assert "不提供采购数量" in brief_three
    three_text = _all_text(app)
    assert SALES_CONSISTENT in three_text
    assert "¥960.00" not in three_text and "12 件" not in three_text

    # Round 4: restore inventory and manually resubmit A100 -> fresh run.
    harness.tools.inventory_timeout = False
    tools_before = len(harness.tools.calls)
    _submit(
        app, kind="overview", day=SOUTH_DAY, region=SOUTH_REGION,
        sku="A100", question=_question("A100"),
    )
    assert not app.exception and not app.error
    run_a100_ok = harness.requests("PUT")[3]["path"].split("/")[5]
    assert len({run_b200, run_c300, run_a100_partial, run_a100_ok}) == 4
    assert _current_run_value(app) == run_a100_ok
    assert _comparison_box(app).value is None
    round4_tools = harness.tools.calls[tools_before:]
    assert [name for name, _ in round4_tools] == [
        "sales_summary", "inventory_status", "warehouse_policy",
    ]
    fourth_text = _all_text(app)
    assert SALES_SECOND_TEXT in fourth_text
    assert seeds["A100"]["stock_text"] in fourth_text
    assert seeds["A100"]["caption"] in fourth_text
    assert POLICY_PASSAGE in fourth_text
    assert _threshold_payload(app, "A100") == seeds["A100"]["threshold_summary"]
    window_four = _runs(harness, thread_id)
    positions_four = {
        row["run_id"]: index + 1 for index, row in enumerate(window_four)
    }
    scope_four = _scope_text(app)
    assert "共 3 种商品，其中有可信报告的 3 种" in scope_four
    assert (
        "未通过核验的记录（未纳入对照；本轮未筛选会话记录列表，从 1 起）："
        f"A100（第 {positions_four[run_a100_partial]} 条：该次库存连续超时）。"
    ) in scope_four
    assert len(_table_rows(app)) == 3
    assert _expected_row_for(
        "A100", seeds["A100"], [positions_four[run_a100_ok]],
    ) in _table_rows(app)
    assert _expected_row_for(
        "B200", seeds["B200"], [positions_four[run_b200]],
    ) in _table_rows(app)
    brief_four = _threshold_brief_text(app)
    assert "低于项数/已核验商品数 = 1/3" in brief_four
    assert (
        "低于项（按固定顺序）：B200（差额 -3，来源第 "
        f"{positions_four[run_b200]} 条）。"
    ) in brief_four
    assert "未核验商品不参与本归纳，不推断其达标。" in brief_four
    assert "缺少可信报告：A100" not in brief_four
    assert "A100（差额" not in brief_four
    assert "缺少可信报告的商品" not in scope_four
    assert "不提供采购数量" in brief_four

    assert {entry["path"].split("/")[3] for entry in harness.requests("PUT")} == {
        thread_id,
    }
    assert not harness.requests("POST", "/agent/tasks")
    baseline = _work_snapshot(harness)
    assert baseline == {
        "puts": 4, "thread_posts": 1, "resumes": 0,
        "planner": 8, "tools": 13, "attempts": 13, "runs": 4,
    }

    # Test forensics use the in-process client directly and are not UI reads.
    log_before_forensics = len(harness.http_log)
    runs_window = _runs(harness, thread_id)
    memory_before = _memory_api(harness, thread_id)
    assert len(harness.http_log) == log_before_forensics
    assert [row["run_id"] for row in runs_window] == [
        run_a100_ok, run_a100_partial, run_c300, run_b200,
    ]
    by_id = {row["run_id"]: row for row in runs_window}
    positions = {
        row["run_id"]: index + 1 for index, row in enumerate(runs_window)
    }
    saved_reports = {
        run_id: copy.deepcopy(by_id[run_id]["report"]) for run_id in by_id
    }
    assert len(memory_before["episodic"]) == 4

    expected_tasks = {
        run_b200: "B200", run_c300: "C300",
        run_a100_partial: "A100", run_a100_ok: "A100",
    }
    for run_id, sku in expected_tasks.items():
        row = by_id[run_id]
        assert row["task"]["kind"] == "overview"
        assert row["task"]["day"] == SOUTH_DAY
        assert row["task"]["region"] == SOUTH_REGION
        assert row["task"]["sku"] == sku
        assert row["report"]["task_id"] == run_id
    started = [
        by_id[run_id]["started_at"]
        for run_id in (run_b200, run_c300, run_a100_partial, run_a100_ok)
    ]
    assert started == sorted(started) and len(set(started)) == 4

    for run_id, sku in (
        (run_b200, "B200"), (run_c300, "C300"), (run_a100_ok, "A100"),
    ):
        report = saved_reports[run_id]
        assert report["status"] == "completed"
        assert report["stop_reason"] == "done"
        assert report["missing_tools"] == []
        assert report["reused_results"] == 0
        assert [section["title"] for section in report["sections"]] == [
            "销售汇总", "库存快照", "仓库制度原文",
        ]
        assert report["sections"][0]["text"] == SALES_SECOND_TEXT
        assert report["sections"][1]["text"] == seeds[sku]["stock_text"]
        assert report["sections"][2]["text"] == POLICY_PASSAGE
        sales_items = [
            item for item in report["evidence"] if item["source_type"] == "sql"
        ]
        stock_items = [
            item for item in report["evidence"] if item["source_type"] == "api"
        ]
        assert len(sales_items) == 1 and len(stock_items) == 1
        sales_item = sales_items[0]
        assert sales_item["snapshot"] == SNAPSHOT
        assert sales_item["query_id"] == "daily_sales_v1"
        assert sales_item["parameters"] == {
            "day": SOUTH_DAY, "region": SOUTH_REGION,
        }
        assert sales_item["data"] == {
            "order_count": 1, "units": 6, "revenue_cents": 48000,
        }
        assert sales_item["content_hash"] == content_digest(
            SalesData.model_validate(sales_item["data"])
        )
        stock_item = stock_items[0]
        assert stock_item["snapshot"] == SNAPSHOT
        assert stock_item["endpoint"] == f"/inventory/{sku}"
        assert stock_item["data"] == seeds[sku]["data"]
        assert stock_item["content_hash"] == content_digest(
            InventoryData.model_validate(stock_item["data"])
        )
        sales_steps = [
            step for step in report["audit"] if step["tool"] == "sales_summary"
        ]
        stock_steps = [
            step for step in report["audit"] if step["tool"] == "inventory_status"
        ]
        assert len(sales_steps) == 1 and len(stock_steps) == 1
        assert (
            sales_steps[0]["status"], sales_steps[0]["code"],
            sales_steps[0]["attempt"], sales_steps[0]["reused"],
        ) == ("ok", "ok", 1, False)
        assert sales_steps[0]["evidence_id"] == sales_item["evidence_id"]
        assert (
            stock_steps[0]["status"], stock_steps[0]["code"],
            stock_steps[0]["attempt"], stock_steps[0]["reused"],
        ) == ("ok", "ok", 1, False)
        assert stock_steps[0]["evidence_id"] == stock_item["evidence_id"]

    partial_report = saved_reports[run_a100_partial]
    assert partial_report["status"] == "partial"
    assert partial_report["stop_reason"] == "missing_evidence"
    assert partial_report["missing_tools"] == ["inventory_status"]
    assert partial_report["retries"] == 1
    assert partial_report["reused_results"] == 0
    assert [section["title"] for section in partial_report["sections"]] == [
        "销售汇总", "仓库制度原文",
    ]
    assert partial_report["sections"][0]["text"] == SALES_SECOND_TEXT
    assert partial_report["sections"][1]["text"] == POLICY_PASSAGE
    assert [item["source_type"] for item in partial_report["evidence"]] == [
        "sql", "document",
    ]
    assert not any(
        item["source_type"] == "api" or item.get("endpoint") == "/inventory/A100"
        for item in partial_report["evidence"]
    )
    partial_sales_steps = [
        step for step in partial_report["audit"]
        if step["tool"] == "sales_summary"
    ]
    partial_stock_steps = [
        step for step in partial_report["audit"]
        if step["tool"] == "inventory_status"
    ]
    assert len(partial_sales_steps) == 1
    assert partial_sales_steps[0]["status"] == "ok"
    assert len(partial_stock_steps) == 2
    assert [
        (step["attempt"], step["status"], step["code"])
        for step in partial_stock_steps
    ] == [
        (1, "failed", "inventory_timeout"),
        (2, "failed", "inventory_timeout"),
    ]
    assert all(
        step["evidence_id"] is None and step["reused"] is False
        for step in partial_stock_steps
    )
    assert partial_stock_steps[0]["execution_key"]
    assert (
        partial_stock_steps[0]["execution_key"]
        == partial_stock_steps[1]["execution_key"]
    )
    assert partial_stock_steps[0]["call_id"]
    assert partial_stock_steps[0]["call_id"] == partial_stock_steps[1]["call_id"]

    report_ids = []
    report_keys = []
    for run_id in (run_b200, run_c300, run_a100_partial, run_a100_ok):
        report = saved_reports[run_id]
        report_ids.append({
            item["evidence_id"] for item in report["evidence"]
            if isinstance(item.get("evidence_id"), str)
        })
        report_keys.append({
            step["execution_key"] for step in report["audit"]
            if isinstance(step.get("execution_key"), str)
        })
    for left in range(len(report_ids)):
        for right in range(left + 1, len(report_ids)):
            assert report_ids[left].isdisjoint(report_ids[right])
            assert report_keys[left].isdisjoint(report_keys[right])

    # Visible memory: load once, then locate the old A100 partial card.
    lookback_start = len(harness.http_log)
    _click(app, "加载记忆")
    assert not app.exception and not app.error
    load_requests = _window_requests(harness, lookback_start)
    assert all(method == "GET" for method, _ in load_requests)
    assert sorted(load_requests) == sorted(
        _expected_window(thread_id) + [("GET", "/agent/memories")]
    )
    assert len(harness.requests("GET", "/agent/memories")) == 1
    assert not harness.requests("GET", "/agent/memories/context")
    assert _work_snapshot(harness) == baseline
    assert _comparison_box(app).value is None

    partial_card = _memory_card(
        app,
        tier_label="情景记忆",
        content_text=SALES_SECOND_TEXT,
        source_label=(
            f"来源报告：业务概览 · {SOUTH_DAY} · {SOUTH_REGION} · "
            f"已加载窗口第 {positions[run_a100_partial]} 条 · 其他运行；"
            "仅可回查，不代表本轮采纳"
        ),
        status_caption=PARTIAL_INVENTORY_STATUS,
        sku_caption=A100_SKU_CAPTION,
    )
    partial_card_text = _block_text(partial_card)
    assert SALES_SECOND_TEXT in partial_card_text
    assert POLICY_PASSAGE in partial_card_text
    assert seeds["A100"]["stock_text"] not in partial_card_text
    assert "A100 在库" not in partial_card_text
    assert A100_SKU_CAPTION in partial_card_text
    completed_card = _memory_card(
        app,
        tier_label="情景记忆",
        content_text=seeds["A100"]["stock_text"],
        source_label=(
            f"来源报告：业务概览 · {SOUTH_DAY} · {SOUTH_REGION} · "
            f"已加载窗口第 {positions[run_a100_ok]} 条 · 当前选中；"
            "仅可回查，不代表本轮采纳"
        ),
        status_caption=COMPLETED_STATUS,
        sku_caption=A100_SKU_CAPTION,
    )
    completed_card_text = _block_text(completed_card)
    assert SALES_SECOND_TEXT in completed_card_text
    assert POLICY_PASSAGE in completed_card_text
    assert seeds["A100"]["stock_text"] in completed_card_text

    before_http = len(harness.http_log)
    _click_card_locate(app, partial_card)
    assert not app.exception and not app.error
    assert _window_requests(harness, before_http) == _expected_window(thread_id)
    assert len(harness.requests("GET", "/agent/memories")) == 1
    assert _current_run_value(app) == run_a100_partial

    returned_text = _all_text(app)
    returned_sections = [_block_text(section) for section in _section_blocks(app)]
    assert PARTIAL_STATUS in returned_text
    assert FAILURE_AUDIT_TEXT in returned_text
    assert "缺少依据：库存快照" in returned_text
    assert SALES_SECOND_TEXT in returned_text
    assert POLICY_PASSAGE in returned_text
    assert "库存依据缺失" in returned_text
    assert seeds["A100"]["stock_text"] not in "\n".join(returned_sections)
    assert seeds["A100"]["caption"] not in returned_text
    assert "安全库存对比" not in returned_text
    assert len(returned_sections) == 2
    assert SALES_SECOND_TEXT in returned_sections[0]
    assert POLICY_PASSAGE in returned_sections[1]
    assert all(expander.label != "库存 HTTP API" for expander in app.expander)
    assert not any(
        payload.get("接口") == "/inventory/A100" for payload in _json_objects(app)
    )
    assert _threshold_payload(app, "A100") is None
    assert _comparison_box(app).value is None

    captions = [str(caption.value) for caption in app.caption]
    assert captions.count(notice_a100) == 1
    assert notice_a100 in returned_text
    box = next(box for box in app.selectbox if box.label == "会话记录")
    assert box.options == [
        workbench_ui._thread_run_label(row, runs_window) for row in runs_window
    ]
    later_position = box.options.index(
        workbench_ui._thread_run_label(by_id[run_a100_ok], runs_window)
    ) + 1
    assert later_position == positions[run_a100_ok]
    expected_hint = (
        workbench_ui.SAME_SCOPE_HISTORY_NOTICE_TEMPLATE.format(count=1)
        + workbench_ui.SAME_SCOPE_HISTORY_POSITION_TEMPLATE.format(
            positions=later_position,
        )
    )
    assert captions.count(expected_hint) == 1
    assert expected_hint in returned_text
    assert run_a100_ok not in expected_hint
    assert run_a100_partial not in expected_hint
    assert _question("A100") not in expected_hint
    visible_partial = "\n".join([
        _comparison_text(app), _scope_text(app), notice_a100, expected_hint,
    ])
    for hidden in (
        run_b200, run_c300, run_a100_partial, run_a100_ok,
        "ev-sales", "ev-stock", "ev-policy", _question("A100"),
        ANALYST_TOKEN, "inventory_timeout", "inventory_status",
    ):
        assert hidden not in visible_partial

    # Selection labels in visible memory follow the current selection.
    _memory_card(
        app,
        tier_label="情景记忆",
        content_text=SALES_SECOND_TEXT,
        source_label=(
            f"来源报告：业务概览 · {SOUTH_DAY} · {SOUTH_REGION} · "
            f"已加载窗口第 {positions[run_a100_partial]} 条 · 当前选中；"
            "仅可回查，不代表本轮采纳"
        ),
        status_caption=PARTIAL_INVENTORY_STATUS,
        sku_caption=A100_SKU_CAPTION,
    )
    _memory_card(
        app,
        tier_label="情景记忆",
        content_text=seeds["A100"]["stock_text"],
        source_label=(
            f"来源报告：业务概览 · {SOUTH_DAY} · {SOUTH_REGION} · "
            f"已加载窗口第 {positions[run_a100_ok]} 条 · 其他运行；"
            "仅可回查，不代表本轮采纳"
        ),
        status_caption=COMPLETED_STATUS,
        sku_caption=A100_SKU_CAPTION,
    )

    # Select the later same-scope record from the history list.
    before_http = len(harness.http_log)
    _select_record(app, run_a100_ok)
    assert not app.exception and not app.error
    assert _window_requests(harness, before_http) == _expected_window(thread_id)
    assert _current_run_value(app) == run_a100_ok
    assert len(harness.requests("GET", "/agent/memories")) == 1
    box = next(box for box in app.selectbox if box.label == "会话记录")
    assert box.options == [
        workbench_ui._thread_run_label(row, runs_window) for row in runs_window
    ]
    assert box.options.index(
        workbench_ui._thread_run_label(by_id[run_a100_ok], runs_window)
    ) + 1 == positions[run_a100_ok]
    assert _table_rows(app) == [
        _expected_row_for("A100", seeds["A100"], [positions[run_a100_ok]]),
        _expected_row_for("B200", seeds["B200"], [positions[run_b200]]),
        _expected_row_for("C300", seeds["C300"], [positions[run_c300]]),
    ]
    full_text = _all_text(app)
    assert SALES_CONSISTENT in full_text
    assert "¥960.00" not in full_text and "12 件" not in full_text
    full_scope = _scope_text(app)
    assert "共 3 种商品，其中有可信报告的 3 种" in full_scope
    assert "缺少可信报告" not in full_scope
    assert (
        "未通过核验的记录（未纳入对照；本轮未筛选会话记录列表，从 1 起）："
        f"A100（第 {positions[run_a100_partial]} 条：该次库存连续超时）。"
    ) in full_scope
    assert "未纳入不等于零库存" in full_scope
    assert "库存缺项只读重查提示" not in full_text
    assert "同范围记录提示" not in full_text
    assert seeds["A100"]["caption"] in full_text
    assert _threshold_payload(app, "A100") == seeds["A100"]["threshold_summary"]
    assert _comparison_box(app).value is None
    visible_full = "\n".join([_comparison_text(app), full_scope])
    for hidden in (
        run_b200, run_c300, run_a100_partial, run_a100_ok,
        "ev-sales", "ev-stock", "ev-policy", _question("A100"),
        ANALYST_TOKEN, "inventory_timeout", "inventory_status",
    ):
        assert hidden not in visible_full

    # Whole lookback stays read-only and leaves reports/memory untouched.
    assert _work_snapshot(harness) == baseline
    log_before_final_forensics = len(harness.http_log)
    final_runs = _runs(harness, thread_id)
    assert _memory_api(harness, thread_id) == memory_before
    assert len(harness.http_log) == log_before_final_forensics
    assert final_runs == runs_window
    final_by_id = {row["run_id"]: row for row in final_runs}
    for run_id, saved in saved_reports.items():
        assert final_by_id[run_id]["report"] == saved

    lookback_entries = harness.http_log[lookback_start:]
    lookback_requests = _window_requests(harness, lookback_start)
    assert all(entry["method"] == "GET" for entry in lookback_entries)
    assert not any(entry["path"].endswith("/resume") for entry in lookback_entries)
    assert not any(entry["path"] == "/agent/tasks" for entry in lookback_entries)
    assert not any(
        entry["path"].startswith("/agent/sources/") for entry in lookback_entries
    )
    assert not any(
        entry["path"] == "/agent/memories/context" for entry in lookback_entries
    )
    assert len(harness.requests("GET", "/agent/memories")) == 1
    expected_lookback = [
        ("GET", "/agent/session"),
        ("GET", "/agent/threads"),
        ("GET", f"/agent/threads/{thread_id}/runs"),
    ] * 3 + [("GET", "/agent/memories")]
    assert sorted(lookback_requests) == sorted(expected_lookback)

    # EA-108: trace the visible B200 low-stock induction back to raw inventory
    # evidence, then fall back to the old A100 timeout record via visible memory.
    phase_start = len(harness.http_log)

    brief_on_a100 = _threshold_brief_text(app)
    brief_match = B200_BRIEF_SOURCE_RE.search(brief_on_a100)
    assert brief_match is not None
    b200_source_position = int(brief_match.group(1))
    assert b200_source_position == positions[run_b200]
    record_box = next(box for box in app.selectbox if box.label == "会话记录")
    assert 1 <= b200_source_position <= len(record_box.options)
    expected_b200_label = record_box.options[b200_source_position - 1]
    assert expected_b200_label == workbench_ui._thread_run_label(
        by_id[run_b200], runs_window,
    )

    before_http = len(harness.http_log)
    _select_index(app, "会话记录", b200_source_position - 1)
    assert not app.exception and not app.error
    _assert_single_read_window(harness, before_http, thread_id)
    selected_b200 = _current_run_value(app)
    assert selected_b200
    assert len(harness.requests("GET", "/agent/memories")) == 1
    assert _work_snapshot(harness) == baseline

    log_before_selected_forensics = len(harness.http_log)
    selected_rows = _runs(harness, thread_id)
    selected_row = next(
        row for row in selected_rows if row["run_id"] == selected_b200
    )
    assert len(harness.http_log) == log_before_selected_forensics
    assert selected_row["task"]["kind"] == "overview"
    assert selected_row["task"]["day"] == SOUTH_DAY
    assert selected_row["task"]["region"] == SOUTH_REGION
    assert selected_row["task"]["sku"] == "B200"
    assert selected_row["report"]["task_id"] == selected_b200
    assert selected_row["report"]["status"] == "completed"
    assert selected_row["report"]["sections"][1]["text"] == seeds["B200"]["stock_text"]
    assert selected_row["report"] == saved_reports[run_b200]
    assert selected_b200 == run_b200

    b200_text = _all_text(app)
    assert seeds["B200"]["stock_text"] in b200_text
    assert seeds["B200"]["caption"] in b200_text
    assert _threshold_payload(app, "B200") == seeds["B200"]["threshold_summary"]
    assert _table_rows(app)[1] == _expected_row_for(
        "B200", seeds["B200"], [b200_source_position],
    )
    assert "低于项数/已核验商品数 = 1/3" in _threshold_brief_text(app)
    assert (
        "低于项（按固定顺序）：B200（差额 -3，来源第 "
        f"{b200_source_position} 条）。"
    ) in _threshold_brief_text(app)
    b200_sections = [_block_text(section) for section in _section_blocks(app)]
    assert len(b200_sections) == 3
    assert SALES_SECOND_TEXT in b200_sections[0]
    assert seeds["B200"]["stock_text"] in b200_sections[1]
    assert POLICY_PASSAGE in b200_sections[2]
    assert seeds["A100"]["stock_text"] not in "\n".join(b200_sections)
    assert seeds["C300"]["stock_text"] not in "\n".join(b200_sections)

    before_http = len(harness.http_log)
    _click(app, "定位对应调用", index=1)
    assert not app.exception and not app.error
    _assert_single_read_window(harness, before_http, thread_id)
    assert len(harness.requests("GET", "/agent/memories")) == 1
    call_box = next(box for box in app.selectbox if box.label == "查看单次调用依据")
    assert call_box.value == 1
    assert call_box.options == [
        "第 1 条 · 销售汇总 · 成功",
        "第 2 条 · 库存快照 · 成功",
        "第 3 条 · 仓库制度 · 成功",
    ]
    assert "▶ 当前定位章节" not in [str(caption.value) for caption in app.caption]
    call_block = _call_entry_block(app)
    call_text = _block_text(call_block)
    assert "**第 2 条调用依据** · 库存快照 · 成功" in call_text
    assert "对应报告章节：第 2 节 · 库存快照" in call_text
    assert "对应依据：库存 HTTP API" in call_text
    assert "数据快照 qh-2026-06-v1" in call_text
    assert workbench_ui.CONTENT_HASH_DISCLAIMER in call_text
    assert "查询参数" not in call_text.replace(
        workbench_ui.CONTENT_HASH_DISCLAIMER, "",
    )
    assert "PostgreSQL 销售汇总" not in call_text
    assert "daily_sales_v1" not in call_text
    assert "A100 在库" not in call_text and "C300 在库" not in call_text
    assert "低于安全库存归纳" not in call_text
    _assert_b200_inventory_payloads(_block_json_objects(call_block))

    b200_api_payloads = [
        payload for payload in _all_json_objects(app)
        if payload.get("接口") == "/inventory/B200"
    ]
    assert b200_api_payloads
    for payload in b200_api_payloads:
        business = payload["业务数据"]
        assert business["商品"] == "B200"
        assert business["快照"] == SNAPSHOT
        on_hand = business["在库"]
        reserved = business["预留"]
        safety_stock = business["安全库存"]
        assert (on_hand, reserved, safety_stock) == (7, 2, 8)
        available = on_hand - reserved
        difference = available - safety_stock
        assert (available, difference) == (5, -3)
        assert business["可用量"] == available
        assert business["安全库存对比"] == {
            "SKU": "B200",
            "固定快照": SNAPSHOT,
            "可用量": available,
            "安全库存": safety_stock,
            "安全库存差额（可用量−安全库存）": difference,
            "阈值对比": "低于",
        }
    all_payloads = _all_json_objects(app)
    assert not [
        payload for payload in all_payloads
        if payload.get("接口") in {"/inventory/A100", "/inventory/C300"}
    ]
    assert not [
        payload for payload in all_payloads
        if (payload.get("业务数据") or {}).get("商品") in {"A100", "C300"}
    ]
    sales_payloads = [
        payload for payload in all_payloads
        if payload.get("查询") == "daily_sales_v1"
    ]
    assert sales_payloads
    for payload in sales_payloads:
        assert "接口" not in payload
        assert "安全库存对比" not in payload.get("业务数据", {})
        assert payload["查询参数"] == {
            "销售日期": SOUTH_DAY, "区域": SOUTH_REGION,
        }
        assert payload["业务数据"]["订单数"] == 1
        assert payload["业务数据"]["销售件数"] == 6
        assert payload["业务数据"]["销售额（元）"] == "¥480.00"

    assert workbench_ui.INVENTORY_THRESHOLD_BRIEF_BOUNDARY_CAPTION in b200_text
    assert workbench_ui.INVENTORY_COMPARISON_BOUNDARY_CAPTION in b200_text
    assert (
        "安全库存对比仅比较当前固定快照；不预测缺货、不生成采购量、不发起业务操作。"
        in b200_text
    )
    assert (
        "销售按日及地区汇总，库存按商品独立查询；低于阈值不等于账实不符，"
        "也不触发 24 小时差异登记制度。"
    ) in b200_text
    assert "销售汇总仅用于确认同范围，不相加、不归因到商品" in b200_text
    for extrapolated in (
        "建议采购", "应采购", "需采购", "建议补货", "需要补货", "补货量",
        "采购 3", "补货 3", "合计缺口", "缺口合计", "当前缺货", "已缺货",
    ):
        assert extrapolated not in b200_text

    before_http = len(harness.http_log)
    _click(app, "定位对应章节")
    assert not app.exception and not app.error
    _assert_single_read_window(harness, before_http, thread_id)
    assert len(harness.requests("GET", "/agent/memories")) == 1
    assert [str(caption.value) for caption in app.caption].count("▶ 当前定位章节") == 1
    focused_sections = _section_blocks(app)
    assert len(focused_sections) == 3
    focused_text = [_block_text(block) for block in focused_sections]
    assert "▶ 当前定位章节" not in focused_text[0]
    assert "▶ 当前定位章节" in focused_text[1]
    assert "▶ 当前定位章节" not in focused_text[2]
    assert seeds["B200"]["stock_text"] in focused_text[1]
    assert seeds["B200"]["caption"] in focused_text[1]
    assert "关联工具调用：第 2 条 · 库存快照 · 成功" in focused_text[1]
    assert workbench_ui.CONTENT_HASH_DISCLAIMER in focused_text[1]
    assert "查询参数" not in focused_text[1].replace(
        workbench_ui.CONTENT_HASH_DISCLAIMER, "",
    )
    assert "PostgreSQL 销售汇总" not in focused_text[1]
    assert "daily_sales_v1" not in focused_text[1]
    assert "订单数" not in focused_text[1]
    assert "A100 在库" not in focused_text[1] and "C300 在库" not in focused_text[1]
    _assert_b200_inventory_payloads(_block_json_objects(focused_sections[1]))
    assert next(
        expander for expander in app.expander
        if expander.label == "库存 HTTP API"
    ).proto.expanded is True
    assert next(box for box in app.selectbox if box.label == "查看单次调用依据").value == 1
    focused_call_block = _call_entry_block(app)
    focused_call_text = _block_text(focused_call_block)
    assert "**第 2 条调用依据** · 库存快照 · 成功" in focused_call_text
    assert "对应报告章节：第 2 节 · 库存快照" in focused_call_text
    assert "对应依据：库存 HTTP API" in focused_call_text
    assert workbench_ui.CONTENT_HASH_DISCLAIMER in focused_call_text
    assert "查询参数" not in focused_call_text.replace(
        workbench_ui.CONTENT_HASH_DISCLAIMER, "",
    )
    assert "PostgreSQL 销售汇总" not in focused_call_text
    assert "daily_sales_v1" not in focused_call_text
    assert "A100 在库" not in focused_call_text and "C300 在库" not in focused_call_text
    _assert_b200_inventory_payloads(_block_json_objects(focused_call_block))

    b200_report = saved_reports[run_b200]
    b200_api_items = [
        item for item in b200_report["evidence"]
        if item.get("source_type") == "api"
    ]
    b200_sql_items = [
        item for item in b200_report["evidence"]
        if item.get("source_type") == "sql"
    ]
    assert len(b200_api_items) == 1 and len(b200_sql_items) == 1
    b200_api = b200_api_items[0]
    b200_sql = b200_sql_items[0]
    b200_audit = b200_report["audit"]
    assert [step["tool"] for step in b200_audit] == [
        "sales_summary", "inventory_status", "warehouse_policy",
    ]
    assert b200_audit[1]["status"] == "ok"
    assert b200_audit[1]["evidence_id"] == b200_report["sections"][1]["evidence_id"]
    assert b200_report["sections"][1]["evidence_id"] == b200_api["evidence_id"]
    assert b200_audit[0]["evidence_id"] == b200_report["sections"][0]["evidence_id"]
    assert b200_report["sections"][0]["evidence_id"] == b200_sql["evidence_id"]
    assert b200_api["evidence_id"] != b200_sql["evidence_id"]
    assert b200_api["endpoint"] == "/inventory/B200"
    assert b200_api["snapshot"] == SNAPSHOT
    assert b200_api["data"] == {
        "sku": "B200",
        "snapshot": SNAPSHOT,
        "on_hand": 7,
        "reserved": 2,
        "safety_stock": 8,
    }
    assert sum(
        1 for item in b200_report["evidence"]
        if item["evidence_id"] == b200_api["evidence_id"]
    ) == 1
    assert sum(
        1 for section in b200_report["sections"]
        if section["evidence_id"] == b200_api["evidence_id"]
    ) == 1
    assert sum(
        1 for step in b200_audit
        if step["evidence_id"] == b200_api["evidence_id"]
    ) == 1
    for other_run in (run_a100_ok, run_c300):
        other_api = [
            item for item in saved_reports[other_run]["evidence"]
            if item.get("source_type") == "api"
        ]
        assert len(other_api) == 1
        assert other_api[0]["evidence_id"] != b200_api["evidence_id"]
        assert other_api[0]["data"]["sku"] != "B200"
        assert other_api[0]["endpoint"] != "/inventory/B200"
        assert other_api[0]["evidence_id"] not in {
            step.get("evidence_id") for step in b200_audit
        }
        assert other_api[0]["evidence_id"] not in {
            section.get("evidence_id") for section in b200_report["sections"]
        }
    assert {
        item["evidence_id"] for item in b200_report["evidence"]
    }.isdisjoint({
        item["evidence_id"]
        for item in saved_reports[run_a100_partial]["evidence"]
    })

    b200_card = _memory_card(
        app,
        tier_label="情景记忆",
        content_text=seeds["B200"]["stock_text"],
        source_label=(
            f"来源报告：业务概览 · {SOUTH_DAY} · {SOUTH_REGION} · "
            f"已加载窗口第 {b200_source_position} 条 · 当前选中；"
            "仅可回查，不代表本轮采纳"
        ),
        status_caption=COMPLETED_STATUS,
        sku_caption=B200_SKU_CAPTION,
    )
    assert SALES_SECOND_TEXT in _block_text(b200_card)
    assert POLICY_PASSAGE in _block_text(b200_card)
    a100_partial_card = _memory_card(
        app,
        tier_label="情景记忆",
        content_text=SALES_SECOND_TEXT,
        source_label=(
            f"来源报告：业务概览 · {SOUTH_DAY} · {SOUTH_REGION} · "
            f"已加载窗口第 {positions[run_a100_partial]} 条 · 其他运行；"
            "仅可回查，不代表本轮采纳"
        ),
        status_caption=PARTIAL_INVENTORY_STATUS,
        sku_caption=A100_SKU_CAPTION,
    )
    assert seeds["A100"]["stock_text"] not in _block_text(a100_partial_card)

    b200_hash = _report_key_hash(thread_id, run_b200)
    assert app.session_state.get(f"trace-call-{b200_hash}") == 1
    assert app.session_state.get(f"section-focus-{b200_hash}") == 1

    before_http = len(harness.http_log)
    _click_card_locate(app, a100_partial_card)
    assert not app.exception and not app.error
    _assert_single_read_window(harness, before_http, thread_id)
    assert len(harness.requests("GET", "/agent/memories")) == 1
    assert _current_run_value(app) == run_a100_partial
    assert _work_snapshot(harness) == baseline

    returned_b200_card = _memory_card(
        app,
        tier_label="情景记忆",
        content_text=seeds["B200"]["stock_text"],
        source_label=(
            f"来源报告：业务概览 · {SOUTH_DAY} · {SOUTH_REGION} · "
            f"已加载窗口第 {b200_source_position} 条 · 其他运行；"
            "仅可回查，不代表本轮采纳"
        ),
        status_caption=COMPLETED_STATUS,
        sku_caption=B200_SKU_CAPTION,
    )
    returned_partial_card = _memory_card(
        app,
        tier_label="情景记忆",
        content_text=SALES_SECOND_TEXT,
        source_label=(
            f"来源报告：业务概览 · {SOUTH_DAY} · {SOUTH_REGION} · "
            f"已加载窗口第 {positions[run_a100_partial]} 条 · 当前选中；"
            "仅可回查，不代表本轮采纳"
        ),
        status_caption=PARTIAL_INVENTORY_STATUS,
        sku_caption=A100_SKU_CAPTION,
    )
    returned_text = _all_text(app)
    assert "业务报告" in [str(item.value) for item in app.subheader]
    assert "记忆（只读）" in [str(item.value) for item in app.subheader]
    assert "情景记忆 4 条" in returned_text
    assert seeds["B200"]["stock_text"] in _block_text(returned_b200_card)
    assert seeds["A100"]["stock_text"] not in _block_text(returned_partial_card)

    returned_sections = [_block_text(section) for section in _section_blocks(app)]
    assert len(returned_sections) == 2
    assert SALES_SECOND_TEXT in returned_sections[0]
    assert POLICY_PASSAGE in returned_sections[1]
    assert "关联工具调用：第 1 条 · 销售汇总 · 成功" in returned_sections[0]
    assert "关联工具调用：第 4 条 · 仓库制度 · 成功" in returned_sections[1]
    returned_section_text = "\n".join(returned_sections)
    assert seeds["B200"]["stock_text"] not in returned_section_text
    assert seeds["B200"]["caption"] not in returned_section_text
    assert seeds["A100"]["stock_text"] not in returned_section_text
    assert "库存 HTTP API" not in returned_section_text
    assert "关联工具调用：第 2 条 · 库存快照 · 成功" not in returned_section_text
    assert all(expander.label != "库存 HTTP API" for expander in app.expander)

    returned_call_text = _block_text(_call_entry_block(app))
    assert "**第 1 条调用依据** · 销售汇总 · 成功" in returned_call_text
    assert "对应报告章节：第 1 节 · 销售汇总" in returned_call_text
    assert "对应依据：PostgreSQL 销售汇总" in returned_call_text
    assert "库存 HTTP API" not in returned_call_text
    assert "B200" not in returned_call_text
    assert "对应报告章节：第 2 节 · 库存快照" not in returned_call_text

    assert "▶ 当前定位章节" not in [str(caption.value) for caption in app.caption]
    assert _threshold_brief_text(app) == ""
    assert "低于安全库存归纳" not in returned_text
    assert "归纳边界" not in returned_text
    assert "安全库存对比" not in returned_text
    assert _threshold_payload(app, "B200") is None
    assert _threshold_payload(app, "A100") is None
    assert not [
        payload for payload in _all_json_objects(app)
        if "接口" in payload
        or "安全库存对比" in (payload.get("业务数据") or {})
    ]
    assert all(
        payload.get("查询") == "daily_sales_v1"
        for payload in _all_json_objects(app)
    )

    assert (
        "共 4 条审计记录 · 成功 2 · 拒绝 0 · 失败 2 · 其中已确认复用 0 条"
        in returned_text
    )
    assert "**2. 库存快照** · 失败" in returned_text
    assert "**3. 库存快照** · 失败" in returned_text
    assert returned_text.count("结果摘要：库存服务超时，未取得有效结果") == 2
    assert (
        "重试关联：首次失败（审计序号 2 · 失败 · 库存查询超时）；"
        "后续重试审计序号 3（失败 · 库存查询超时）"
    ) in returned_text
    assert (
        "重试关联：首次失败审计序号 2（失败 · 库存查询超时）；"
        "本次重试审计序号 3（失败 · 库存查询超时）"
    ) in returned_text
    call_box = next(box for box in app.selectbox if box.label == "查看单次调用依据")
    assert call_box.value == 0
    assert call_box.options == [
        "第 1 条 · 销售汇总 · 成功",
        "第 2 条 · 库存快照 · 失败",
        "第 3 条 · 库存快照 · 失败",
        "第 4 条 · 仓库制度 · 成功",
    ]

    state_keys = [key for key in app.session_state.keys() if isinstance(key, str)]
    assert not [key for key in state_keys if key.startswith("section-focus-")]
    a100_partial_hash = _report_key_hash(thread_id, run_a100_partial)
    trace_keys = [key for key in state_keys if key.startswith("trace-call-")]
    assert trace_keys == [f"trace-call-{a100_partial_hash}"]
    assert app.session_state.get(f"trace-call-{a100_partial_hash}") == 0
    assert f"trace-call-{b200_hash}" not in state_keys
    assert f"section-focus-{b200_hash}" not in state_keys

    phase_entries = harness.http_log[phase_start:]
    assert all(entry["method"] == "GET" for entry in phase_entries)
    assert not any(
        entry["path"].endswith("/resume")
        or entry["path"] == "/agent/tasks"
        or entry["path"].startswith("/agent/sources/")
        or entry["path"] == "/agent/memories/context"
        for entry in phase_entries
    )
    assert len(harness.requests("GET", "/agent/memories")) == 1
    phase_requests = _window_requests(harness, phase_start)
    expected_window_requests = _expected_window(thread_id) * 4
    assert len(phase_requests) == len(expected_window_requests) == 12
    assert sorted(phase_requests) == sorted(expected_window_requests)
    for method, path in _expected_window(thread_id):
        assert phase_requests.count((method, path)) == 4
    assert len(phase_entries) == 12
    assert _work_snapshot(harness) == baseline
    assert len(harness.requests("PUT")) == 4
    assert not harness.requests("POST", "/agent/tasks")
    assert len(harness.requests("POST", "/agent/threads")) == 1

    log_before_final_forensics = len(harness.http_log)
    final_runs = _runs(harness, thread_id)
    final_memory = _memory_api(harness, thread_id)
    assert len(harness.http_log) == log_before_final_forensics
    assert final_memory == memory_before
    assert final_runs == runs_window
    final_by_id = {row["run_id"]: row for row in final_runs}
    for run_id, saved in saved_reports.items():
        assert final_by_id[run_id]["report"] == saved


def _synthetic_inventory_report(
    sku: str, seed: dict, shared_evidence_id: str,
) -> dict:
    sales_data = SalesData(order_count=1, units=6, revenue_cents=48000)
    inventory_data = InventoryData(**seed["data"])
    return {
        "audit": [
            {
                "tool": "sales_summary",
                "status": "ok",
                "code": "ok",
                "evidence_id": f"ev-sales-{sku}",
            },
            {
                "tool": "inventory_status",
                "status": "ok",
                "code": "ok",
                "evidence_id": shared_evidence_id,
            },
        ],
        "evidence": [
            {
                "source_type": "sql",
                "evidence_id": f"ev-sales-{sku}",
                "snapshot": SNAPSHOT,
                "query_id": "daily_sales_v1",
                "parameters": {"day": SOUTH_DAY, "region": SOUTH_REGION},
                "data": sales_data.model_dump(mode="json"),
                "content_hash": content_digest(sales_data),
            },
            {
                "source_type": "api",
                "evidence_id": shared_evidence_id,
                "snapshot": SNAPSHOT,
                "endpoint": f"/inventory/{sku}",
                "data": inventory_data.model_dump(mode="json"),
                "content_hash": content_digest(inventory_data),
            },
        ],
        "sections": [
            {
                "title": "销售汇总",
                "text": SALES_SECOND_TEXT,
                "evidence_id": f"ev-sales-{sku}",
            },
            {
                "title": "库存快照",
                "text": seed["stock_text"],
                "evidence_id": shared_evidence_id,
            },
        ],
    }


def test_same_evidence_id_across_reports_binds_within_report():
    """Cross-report evidence-id reuse must not break per-report binding."""
    shared_evidence_id = "ev-stock-shared"
    reports = {
        sku: _synthetic_inventory_report(sku, _seed_inventory(sku), shared_evidence_id)
        for sku in ("B200", "C300")
    }

    # Precondition: two different SKU reports really reuse the same local id.
    for report in reports.values():
        assert shared_evidence_id in {
            item["evidence_id"] for item in report["evidence"]
        }
        assert shared_evidence_id in {
            section["evidence_id"] for section in report["sections"]
        }

    for sku in ("B200", "C300"):
        report = reports[sku]
        # show_report binds only the current report's audit/evidence/sections,
        # so a reused id in another report must not leak into this binding.
        links = workbench_ui.evidence_links(
            report["audit"], report["evidence"], report["sections"],
        )
        inventory_call = links["calls"][1]
        assert inventory_call["matched"] is True
        assert inventory_call["section_index"] == 1
        assert inventory_call["section_title"] == "库存快照"
        inventory_section = links["sections"][1]
        assert inventory_section["matched"] is True
        assert inventory_section["call_order"] == 2
        assert inventory_section["tool"] == "库存快照"
        item = report["evidence"][1]
        assert item["data"]["sku"] == sku
        assert item["endpoint"] == f"/inventory/{sku}"
        summary = workbench_ui._inventory_threshold_summary(
            item, verified=inventory_call["matched"],
        )
        assert summary == _seed_inventory(sku)["threshold_summary"]

    b200_item = reports["B200"]["evidence"][1]
    c300_item = reports["C300"]["evidence"][1]
    assert b200_item["evidence_id"] == c300_item["evidence_id"] == shared_evidence_id
    assert b200_item["data"] != c300_item["data"]
    assert b200_item["endpoint"] != c300_item["endpoint"]
