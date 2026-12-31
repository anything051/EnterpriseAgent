"""EA-096: offline comparison-memory-failure report linked replay.

Reuses the EA-083F RequeryHarness (AppTest workbench, in-process FastAPI
routes, bearer authentication, thread ownership, SQLite memory store and
LangGraph graph; only the planner, tools, RAG boundary and Redis limiter are
synthetic) to run three synthetic rounds in one thread:

1. 2026-06-01 South China sales summary.
2. 2026-06-02 South China C300 overview with persistent inventory timeout.
3. The same overview scope resubmitted after the synthetic inventory recovers.

The test then links a valid comparison to a source-navigation jump into the
first round, a memory-card locate back into the failed second round, and a
later-day navigation that must resolve to the completed third round instead of
the same-day failed record. No product code, historical evidence, holdout or
public dataset is touched; internal identifiers and raw requests are not
echoed in navigation feedback.
"""

from __future__ import annotations

import copy
from hashlib import sha256

from fastapi.testclient import TestClient
import httpx
import pytest

from enterprise_rag.apps.enterprise_agent import ui as workbench_ui
from enterprise_rag.apps.enterprise_agent.contracts import InventoryData, SalesData
from enterprise_rag.apps.enterprise_agent.tools import content_digest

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
from test_comparison_source_navigation import (
    EARLIER_LABEL,
    LATER_LABEL,
    _call_box_value,
    _current_run_value,
)
from test_demo_rehearsal import (
    POLICY_PASSAGE,
    POLICY_SOURCE_TEXT,
    SALES_SECOND_TEXT,
    SNAPSHOT,
    STOCK_C300_TEXT,
    _memory_api,
    _work_snapshot,
)
from test_memory_report_status import (
    COMPLETED_STATUS,
    PARTIAL_INVENTORY_STATUS,
    _click_card_locate,
    _expected_window,
    _window_requests,
)
from test_requery_comparison import (
    FAILURE_AUDIT_TEXT,
    PARTIAL_STATUS,
    SKU_CAPTION_C300,
    RequeryHarness,
    _open_analyst,
    _runs,
)
from test_workbench_api import (
    _FakeRedisFactory,
    _all_text,
    _click,
    _json_objects,
    _select,
)
from test_workbench_scenarios import _block_text, _section_blocks

STALE_DIFFERENCES = (
    FORWARD_CAPTION,
    EARLIER_CAPTION,
    LATER_CAPTION,
    DIFFERENCE_CAPTION,
    "差额（后日−前日）",
    "订单笔数 0 笔",
    "件数 +3 件",
    "金额 ¥180.00",
)


def _memory_card(
    app, *, tier_label: str, content_text: str, source_label: str,
    status_caption: str | None = None, sku_caption: str | None = None,
):
    marker = f"**{tier_label} "
    matches = []
    for block in app.container:
        markdowns = [
            str(getattr(markdown, "value", ""))
            for markdown in getattr(block, "markdown", [])
        ]
        text = _block_text(block)
        if (
            any(markdown.startswith(marker) for markdown in markdowns)
            and content_text in text
            and source_label in text
            and (status_caption is None or status_caption in text)
            and (sku_caption is None or sku_caption in text)
        ):
            matches.append(block)
    assert len(matches) == 1, (
        f"expected one {tier_label} card with {content_text!r} and "
        f"{source_label!r}, got {len(matches)}"
    )
    return matches[0]


def _report_bindings(report: dict) -> tuple[set[str], set[str]]:
    evidence_ids = {
        item["evidence_id"] for item in report["evidence"]
        if isinstance(item.get("evidence_id"), str)
    }
    execution_keys = {
        step["execution_key"] for step in report["audit"]
        if isinstance(step.get("execution_key"), str)
    }
    return evidence_ids, execution_keys


def _report_key_hash(thread_id: str, run_id: str, report: dict) -> str:
    task_id = str(report.get("task_id") or "")
    return sha256(f"{thread_id}:{run_id}|{task_id}".encode("utf-8")).hexdigest()[:16]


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


def test_apptest_comparison_memory_replay_across_failure_report(harness):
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

    # Round 2: same overview scope with persistent inventory timeout -> partial.
    harness.tools.inventory_timeout = True
    _submit(
        app, kind="overview", day="2026-06-02", region="华南", sku="C300",
        question=SOUTH_OVERVIEW_QUESTION,
    )
    assert not app.exception and not app.error
    partial_run = harness.requests("PUT")[1]["path"].split("/")[5]
    assert partial_run != first_run
    partial_text = _all_text(app)
    assert PARTIAL_STATUS in partial_text
    assert FAILURE_AUDIT_TEXT in partial_text
    assert "缺少依据：库存快照" in partial_text
    assert STOCK_C300_TEXT not in "\n".join(
        _block_text(section) for section in _section_blocks(app)
    )
    assert THRESHOLD_CAPTION not in partial_text

    # Round 3: restore the synthetic inventory and submit the same business
    # parameters again; this must be a fresh run, not a resume.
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
    assert SALES_SECOND_TEXT in third_text
    assert STOCK_C300_TEXT in third_text
    assert POLICY_PASSAGE in third_text
    assert THRESHOLD_CAPTION in third_text
    assert _comparison_box(app).value is None

    # Test forensics use the in-process client directly; they are not UI
    # requests and must not appear in http_log.
    log_before_forensics = len(harness.http_log)
    runs_after_third = _runs(harness, thread_id)
    memory_before = _memory_api(harness, thread_id)
    assert len(harness.http_log) == log_before_forensics

    by_id = {row["run_id"]: row for row in runs_after_third}
    assert set(by_id) == {first_run, partial_run, third_run}
    saved_reports = {
        run_id: copy.deepcopy(by_id[run_id]["report"])
        for run_id in (first_run, partial_run, third_run)
    }
    first_report = saved_reports[first_run]
    partial_report = saved_reports[partial_run]
    third_report = saved_reports[third_run]
    assert first_report["task_id"] == first_run
    assert partial_report["task_id"] == partial_run
    assert third_report["task_id"] == third_run
    first_hash = _report_key_hash(thread_id, first_run, first_report)
    partial_hash = _report_key_hash(thread_id, partial_run, partial_report)
    third_hash = _report_key_hash(thread_id, third_run, third_report)
    assert len({first_hash, partial_hash, third_hash}) == 3

    # Round 1: exactly one sales call, one sales section and one SQL evidence.
    assert first_report["status"] == "completed"
    assert first_report["missing_tools"] == []
    assert len(first_report["audit"]) == 1
    first_step = first_report["audit"][0]
    assert first_step["tool"] == "sales_summary"
    assert (
        first_step["status"], first_step["code"],
        first_step["attempt"], first_step["reused"],
    ) == ("ok", "ok", 1, False)
    first_sql = [
        item for item in first_report["evidence"] if item["source_type"] == "sql"
    ]
    assert len(first_sql) == 1
    assert first_sql[0]["parameters"] == {"day": "2026-06-01", "region": "华南"}
    assert first_sql[0]["data"] == {
        "order_count": 1, "units": 3, "revenue_cents": 30000,
    }
    assert first_sql[0]["content_hash"] == content_digest(
        SalesData.model_validate(first_sql[0]["data"])
    )
    assert first_sql[0]["evidence_id"] == first_step["evidence_id"]
    assert [section["title"] for section in first_report["sections"]] == ["销售汇总"]
    assert first_report["sections"][0] == {
        "title": "销售汇总",
        "text": SOUTH_FIRST_TEXT,
        "evidence_id": first_sql[0]["evidence_id"],
    }

    # Round 2: exactly two failed inventory attempts and zero inventory evidence.
    assert partial_report["status"] == "partial"
    assert partial_report["missing_tools"] == ["inventory_status"]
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

    # Round 3: completed overview with fresh inventory evidence.
    assert third_report["status"] == "completed"
    assert third_report["missing_tools"] == []
    assert third_report["reused_results"] == 0
    third_stock = [
        item for item in third_report["evidence"] if item["source_type"] == "api"
    ]
    assert len(third_stock) == 1
    assert third_stock[0]["endpoint"] == "/inventory/C300"
    assert third_stock[0]["data"] == {
        "sku": "C300", "snapshot": SNAPSHOT,
        "on_hand": 11, "reserved": 1, "safety_stock": 9,
    }
    assert third_stock[0]["content_hash"] == content_digest(
        InventoryData.model_validate(third_stock[0]["data"])
    )

    first_ids, first_keys = _report_bindings(first_report)
    partial_ids, partial_keys = _report_bindings(partial_report)
    third_ids, third_keys = _report_bindings(third_report)
    assert first_ids.isdisjoint(partial_ids)
    assert first_ids.isdisjoint(third_ids)
    assert partial_ids.isdisjoint(third_ids)
    assert first_keys.isdisjoint(partial_keys)
    assert first_keys.isdisjoint(third_keys)
    assert partial_keys.isdisjoint(third_keys)

    baseline = _work_snapshot(harness)
    assert baseline == {
        "puts": 3, "thread_posts": 1, "resumes": 0,
        "planner": 5, "tools": 8, "attempts": 8, "runs": 3,
    }
    phase_start = len(harness.http_log)

    # Load memory once (read-only), then establish a valid comparison from
    # round 3 against round 1.
    before_http = len(harness.http_log)
    _click(app, "加载记忆")
    assert not app.exception and not app.error
    load_requests = _window_requests(harness, before_http)
    assert all(method == "GET" for method, _ in load_requests)
    assert sorted(load_requests) == sorted(
        _expected_window(thread_id) + [("GET", "/agent/memories")]
    )
    assert len(harness.requests("GET", "/agent/memories")) == 1
    assert not harness.requests("GET", "/agent/memories/context")
    assert _comparison_box(app).value is None
    assert _work_snapshot(harness) == baseline
    assert _memory_api(harness, thread_id) == memory_before

    completed_card = _memory_card(
        app,
        tier_label="情景记忆",
        content_text=STOCK_C300_TEXT,
        source_label=(
            "来源报告：业务概览 · 2026-06-02 · 华南 · "
            "已加载窗口第 1 条 · 当前选中；仅可回查，不代表本轮采纳"
        ),
        status_caption=COMPLETED_STATUS,
        sku_caption=SKU_CAPTION_C300,
    )
    assert SALES_SECOND_TEXT in _block_text(completed_card)
    partial_card = _memory_card(
        app,
        tier_label="情景记忆",
        content_text=SALES_SECOND_TEXT,
        source_label=(
            "来源报告：业务概览 · 2026-06-02 · 华南 · "
            "已加载窗口第 2 条 · 其他运行；仅可回查，不代表本轮采纳"
        ),
        status_caption=PARTIAL_INVENTORY_STATUS,
        sku_caption=SKU_CAPTION_C300,
    )
    assert STOCK_C300_TEXT not in _block_text(partial_card)

    before_http = len(harness.http_log)
    _comparison_box(app).select(first_run).run()
    assert not app.exception and not app.error
    assert _window_requests(harness, before_http) == _expected_window(thread_id)
    assert len(harness.requests("GET", "/agent/memories")) == 1
    assert _comparison_box(app).value == first_run
    assert app.session_state.get(workbench_ui.SALES_COMPARISON_SELECTION_KEY) == first_run
    valid_text = _all_text(app)
    assert FORWARD_CAPTION in valid_text
    assert EARLIER_CAPTION in valid_text
    assert LATER_CAPTION in valid_text
    assert DIFFERENCE_CAPTION in valid_text
    assert "订单笔数 0 笔" in valid_text
    assert "件数 +3 件" in valid_text
    assert "金额 ¥180.00" in valid_text
    assert _work_snapshot(harness) == baseline
    assert _memory_api(harness, thread_id) == memory_before

    # From round 3, actually click the earlier-day source button. It must
    # jump to the first round, focus its only sales call and section, and
    # clear the comparison selection and old difference.
    before_http = len(harness.http_log)
    _click(app, EARLIER_LABEL)
    assert not app.exception and not app.error
    assert _window_requests(harness, before_http) == _expected_window(thread_id)
    assert len(harness.requests("GET", "/agent/memories")) == 1
    assert _current_run_value(app) == first_run
    assert _comparison_box(app).value is None
    assert app.session_state.get(workbench_ui.SALES_COMPARISON_SELECTION_KEY) is None
    assert app.session_state.get(f"trace-call-{first_hash}") == 0
    assert app.session_state.get(f"section-focus-{first_hash}") == 0
    assert _call_box_value(app) == 0
    call_box = next(box for box in app.selectbox if box.label == "查看单次调用依据")
    assert len(call_box.options) == 1
    switched_infos = [
        str(info.value) for info in app.info
        if "已切换到前日销售记录" in str(info.value)
    ]
    assert switched_infos == [
        "已切换到前日销售记录并定位对应销售依据；原比较选择已清除，未自动重算或提交。"
    ]
    for value in switched_infos:
        for hidden in (first_run, partial_run, third_run, first_sql[0]["evidence_id"]):
            assert hidden not in value
    switched_text = _all_text(app)
    for stale in STALE_DIFFERENCES:
        assert stale not in switched_text
    first_sections = [_block_text(section) for section in _section_blocks(app)]
    assert len(first_sections) == 1
    assert SOUTH_FIRST_TEXT in first_sections[0]
    assert "▶ 当前定位章节" in first_sections[0]
    sales_payloads = [
        payload for payload in _json_objects(app)
        if payload.get("查询") == "daily_sales_v1"
    ]
    assert sales_payloads
    assert all(
        payload["查询参数"] == {"销售日期": "2026-06-01", "区域": "华南"}
        and payload["业务数据"]["订单数"] == 1
        and payload["业务数据"]["销售件数"] == 3
        and payload["业务数据"]["销售额（分）"] == 30000
        and payload["业务数据"]["销售额（元）"] == "¥300.00"
        for payload in sales_payloads
    )
    assert _work_snapshot(harness) == baseline
    assert _memory_api(harness, thread_id) == memory_before
    assert _runs(harness, thread_id) == runs_after_third

    # The source label now marks round 1 as the current selection.
    first_card = _memory_card(
        app,
        tier_label="情景记忆",
        content_text=SOUTH_FIRST_TEXT,
        source_label=(
            "来源报告：销售汇总 · 2026-06-01 · 华南 · "
            "已加载窗口第 3 条 · 当前选中；仅可回查，不代表本轮采纳"
        ),
        status_caption=COMPLETED_STATUS,
    )
    assert SKU_CAPTION_C300 not in _block_text(first_card)

    # Locate round 2 through the visible partial memory card (content and
    # source label). The failed audit and zero inventory evidence must show,
    # and old difference/focus must stay cleared.
    partial_card = _memory_card(
        app,
        tier_label="情景记忆",
        content_text=SALES_SECOND_TEXT,
        source_label=(
            "来源报告：业务概览 · 2026-06-02 · 华南 · "
            "已加载窗口第 2 条 · 其他运行；仅可回查，不代表本轮采纳"
        ),
        status_caption=PARTIAL_INVENTORY_STATUS,
        sku_caption=SKU_CAPTION_C300,
    )
    partial_card_text = _block_text(partial_card)
    assert SALES_SECOND_TEXT in partial_card_text
    assert POLICY_PASSAGE in partial_card_text
    assert STOCK_C300_TEXT not in partial_card_text
    assert SKU_CAPTION_C300 in partial_card_text

    before_http = len(harness.http_log)
    _click_card_locate(app, partial_card)
    assert not app.exception and not app.error
    assert _window_requests(harness, before_http) == _expected_window(thread_id)
    assert len(harness.requests("GET", "/agent/memories")) == 1
    assert _current_run_value(app) == partial_run

    returned_text = _all_text(app)
    returned_sections = [_block_text(section) for section in _section_blocks(app)]
    assert PARTIAL_STATUS in returned_text
    assert FAILURE_AUDIT_TEXT in returned_text
    assert "缺少依据：库存快照" in returned_text
    assert SALES_SECOND_TEXT in returned_text
    assert POLICY_PASSAGE in returned_text
    assert "库存依据缺失" in returned_text
    assert STOCK_C300_TEXT not in "\n".join(returned_sections)
    assert THRESHOLD_CAPTION not in returned_text
    assert "安全库存对比" not in returned_text
    assert len(returned_sections) == 2
    assert SALES_SECOND_TEXT in returned_sections[0]
    assert POLICY_PASSAGE in returned_sections[1]
    assert all(expander.label != "库存 HTTP API" for expander in app.expander)
    assert not any(
        payload.get("接口") == "/inventory/C300"
        for payload in _json_objects(app)
    )
    assert _comparison_box(app).value is None
    for stale in STALE_DIFFERENCES:
        assert stale not in returned_text
    assert "▶ 当前定位章节" not in returned_text

    # Independent full-state check for the return to round 2: bind the
    # current source key and original-text button to the actual thread,
    # partial run, partial report and policy section; keep only the current
    # trace-call default; old section focus, comparison, source navigation
    # and pending navigation state stay clear; other reports' source keys
    # and any original-text request are absent.
    policy_section_indexes = [
        index for index, section in enumerate(partial_report["sections"])
        if section.get("title") == "仓库制度原文"
    ]
    assert policy_section_indexes == [1]
    policy_section_index = policy_section_indexes[0]
    policy_evidence_id = partial_report["sections"][policy_section_index]["evidence_id"]
    policy_evidence = [
        item for item in partial_report["evidence"]
        if item.get("evidence_id") == policy_evidence_id
    ]
    assert len(policy_evidence) == 1
    assert policy_evidence[0]["source_type"] == "document"
    expected_source_key = f"source-{partial_hash}-{policy_section_index}"
    source_buttons = [
        button for button in app.button
        if button.label == "读取完整原文单元"
    ]
    assert [button.key for button in source_buttons] == [expected_source_key]
    assert [
        button.key for button in app.button
        if isinstance(button.key, str) and button.key.startswith("source-")
    ] == [expected_source_key]
    other_report_hashes = {first_hash, third_hash}
    assert other_report_hashes.isdisjoint({partial_hash})
    source_state_keys = [
        key for key in app.session_state.keys()
        if isinstance(key, str) and key.startswith("source-")
    ]
    assert set(source_state_keys) == {expected_source_key}
    assert app.session_state.get(expected_source_key) is False
    assert [button.value for button in source_buttons] == [False]
    assert not any(
        isinstance(key, str) and any(h in key for h in other_report_hashes)
        for key in app.session_state.keys()
    )
    assert not any(
        isinstance(button.key, str)
        and any(h in button.key for h in other_report_hashes)
        for button in app.button
    )
    assert not [
        key for key in app.session_state.keys()
        if isinstance(key, str) and key.startswith("trace-call-")
        and key != f"trace-call-{partial_hash}"
    ]
    assert app.session_state.get(f"trace-call-{partial_hash}") == 0
    call_boxes = [
        box for box in app.selectbox if box.label == "查看单次调用依据"
    ]
    assert len(call_boxes) == 1
    assert call_boxes[0].value == 0
    assert not [
        key for key in app.session_state.keys()
        if isinstance(key, str) and key.startswith("section-focus-")
    ]
    assert app.session_state.get(workbench_ui.SALES_COMPARISON_SELECTION_KEY) is None
    assert app.session_state.get(workbench_ui.SALES_SOURCE_NAV_KEY) is None
    assert app.session_state.get(workbench_ui.MEMORY_PENDING_RUN_KEY) is None
    assert not [
        key for key in app.session_state.keys()
        if isinstance(key, str) and key.startswith("trace-nav-")
    ]
    assert not [
        key for key in app.session_state.keys()
        if isinstance(key, str) and key.startswith("sales-source-nav-")
    ]
    policy_expanders = [
        expander for expander in app.expander
        if expander.label == "仓库制度原文"
    ]
    assert len(policy_expanders) == 1
    assert policy_expanders[0].proto.expanded is False
    assert POLICY_SOURCE_TEXT not in "\n".join(
        str(element.value) for element in policy_expanders[0].text
    )
    assert harness.tools.policy_source_calls == []
    assert not [
        entry for entry in harness.http_log
        if entry["path"].startswith("/agent/sources/")
    ]

    assert _work_snapshot(harness) == baseline
    assert _memory_api(harness, thread_id) == memory_before
    assert _runs(harness, thread_id) == runs_after_third

    partial_card = _memory_card(
        app,
        tier_label="情景记忆",
        content_text=SALES_SECOND_TEXT,
        source_label=(
            "来源报告：业务概览 · 2026-06-02 · 华南 · "
            "已加载窗口第 2 条 · 当前选中；仅可回查，不代表本轮采纳"
        ),
        status_caption=PARTIAL_INVENTORY_STATUS,
        sku_caption=SKU_CAPTION_C300,
    )
    completed_card = _memory_card(
        app,
        tier_label="情景记忆",
        content_text=STOCK_C300_TEXT,
        source_label=(
            "来源报告：业务概览 · 2026-06-02 · 华南 · "
            "已加载窗口第 1 条 · 其他运行；仅可回查，不代表本轮采纳"
        ),
        status_caption=COMPLETED_STATUS,
        sku_caption=SKU_CAPTION_C300,
    )

    # Select round 3 in the history list, then compare with round 1 again to
    # reproduce 0 orders, +3 units and ¥180.
    before_http = len(harness.http_log)
    _select(app, "会话记录", third_run)
    assert not app.exception and not app.error
    assert _window_requests(harness, before_http) == _expected_window(thread_id)
    assert _current_run_value(app) == third_run
    assert _comparison_box(app).value is None
    assert len(harness.requests("GET", "/agent/memories")) == 1
    third_policy_section_indexes = [
        index for index, section in enumerate(third_report["sections"])
        if section.get("title") == "仓库制度原文"
    ]
    assert len(third_policy_section_indexes) == 1
    third_policy_section_index = third_policy_section_indexes[0]
    third_policy_evidence_id = third_report["sections"][third_policy_section_index][
        "evidence_id"
    ]
    third_policy_evidence = [
        item for item in third_report["evidence"]
        if item.get("evidence_id") == third_policy_evidence_id
    ]
    assert len(third_policy_evidence) == 1
    assert third_policy_evidence[0]["source_type"] == "document"
    expected_third_source_key = f"source-{third_hash}-{third_policy_section_index}"
    third_source_buttons = [
        button for button in app.button
        if button.label == "读取完整原文单元"
    ]
    assert [button.key for button in third_source_buttons] == [
        expected_third_source_key
    ]
    assert [button.value for button in third_source_buttons] == [False]
    third_source_state_keys = [
        key for key in app.session_state.keys()
        if isinstance(key, str) and key.startswith("source-")
    ]
    assert set(third_source_state_keys) == {expected_third_source_key}
    assert app.session_state.get(expected_third_source_key) is False
    other_third_report_hashes = {first_hash, partial_hash}
    assert not any(
        isinstance(key, str) and any(h in key for h in other_third_report_hashes)
        for key in app.session_state.keys()
    )
    assert not any(
        isinstance(button.key, str)
        and any(h in button.key for h in other_third_report_hashes)
        for button in app.button
    )
    assert harness.tools.policy_source_calls == []
    assert not [
        entry for entry in harness.http_log
        if entry["path"].startswith("/agent/sources/")
    ]

    before_http = len(harness.http_log)
    _comparison_box(app).select(first_run).run()
    assert not app.exception and not app.error
    assert _window_requests(harness, before_http) == _expected_window(thread_id)
    assert _comparison_box(app).value == first_run
    reproduced_text = _all_text(app)
    assert FORWARD_CAPTION in reproduced_text
    assert DIFFERENCE_CAPTION in reproduced_text
    assert "订单笔数 0 笔" in reproduced_text
    assert "件数 +3 件" in reproduced_text
    assert "金额 ¥180.00" in reproduced_text
    assert _work_snapshot(harness) == baseline
    assert _memory_api(harness, thread_id) == memory_before

    # Current is round 3 (the later day): the later-day button must stay on
    # round 3 and focus its sales evidence, never jumping to the same-day
    # failed round 2 record.
    before_http = len(harness.http_log)
    _click(app, LATER_LABEL)
    assert not app.exception and not app.error
    assert _window_requests(harness, before_http) == _expected_window(thread_id)
    assert _current_run_value(app) == third_run
    assert _comparison_box(app).value == first_run
    assert app.session_state.get(workbench_ui.SALES_COMPARISON_SELECTION_KEY) == first_run
    assert app.session_state.get(f"trace-call-{third_hash}") == 0
    assert app.session_state.get(f"section-focus-{third_hash}") == 0
    assert app.session_state.get(f"trace-call-{partial_hash}") is None
    assert app.session_state.get(f"section-focus-{partial_hash}") is None
    assert _call_box_value(app) == 0
    same_report_captions = [
        str(caption.value) for caption in app.caption
        if "已定位当前记录中的后日销售依据" in str(caption.value)
    ]
    assert same_report_captions == [
        "已定位当前记录中的后日销售依据；比较选择保持不变，未重算或提交。"
    ]
    same_text = _all_text(app)
    assert DIFFERENCE_CAPTION in same_text
    assert "件数 +3 件" in same_text
    assert "金额 ¥180.00" in same_text
    third_sections = [_block_text(section) for section in _section_blocks(app)]
    assert len(third_sections) == 3
    assert SALES_SECOND_TEXT in third_sections[0]
    assert "▶ 当前定位章节" in third_sections[0]
    assert "▶ 当前定位章节" not in third_sections[1]
    assert "▶ 当前定位章节" not in third_sections[2]
    assert _work_snapshot(harness) == baseline
    assert _memory_api(harness, thread_id) == memory_before

    # Jump back to round 1 through the earlier-day button, then compare with
    # round 3 and click the later-day button again. It must land on round 3,
    # not the same-day failed record.
    before_http = len(harness.http_log)
    _click(app, EARLIER_LABEL)
    assert not app.exception and not app.error
    assert _window_requests(harness, before_http) == _expected_window(thread_id)
    assert _current_run_value(app) == first_run
    assert _comparison_box(app).value is None
    assert app.session_state.get(f"trace-call-{partial_hash}") is None

    before_http = len(harness.http_log)
    _comparison_box(app).select(third_run).run()
    assert not app.exception and not app.error
    assert _window_requests(harness, before_http) == _expected_window(thread_id)
    assert _comparison_box(app).value == third_run
    cross_valid_text = _all_text(app)
    assert FORWARD_CAPTION in cross_valid_text
    assert DIFFERENCE_CAPTION in cross_valid_text
    assert "件数 +3 件" in cross_valid_text
    assert "金额 ¥180.00" in cross_valid_text

    before_http = len(harness.http_log)
    _click(app, LATER_LABEL)
    assert not app.exception and not app.error
    assert _window_requests(harness, before_http) == _expected_window(thread_id)
    assert _current_run_value(app) == third_run
    assert _current_run_value(app) != partial_run
    assert _comparison_box(app).value is None
    assert app.session_state.get(workbench_ui.SALES_COMPARISON_SELECTION_KEY) is None
    assert app.session_state.get(f"trace-call-{third_hash}") == 0
    assert app.session_state.get(f"section-focus-{third_hash}") == 0
    assert app.session_state.get(f"trace-call-{partial_hash}") is None
    assert app.session_state.get(f"section-focus-{partial_hash}") is None
    assert _call_box_value(app) == 0
    assert len(
        next(box for box in app.selectbox if box.label == "查看单次调用依据").options
    ) == 3
    switched_later_infos = [
        str(info.value) for info in app.info
        if "已切换到后日销售记录" in str(info.value)
    ]
    assert switched_later_infos == [
        "已切换到后日销售记录并定位对应销售依据；原比较选择已清除，未自动重算或提交。"
    ]
    for value in switched_later_infos:
        for hidden in (first_run, partial_run, third_run, third_stock[0]["evidence_id"]):
            assert hidden not in value
    later_text = _all_text(app)
    for stale in STALE_DIFFERENCES:
        assert stale not in later_text
    later_sections = [_block_text(section) for section in _section_blocks(app)]
    assert len(later_sections) == 3
    assert SALES_SECOND_TEXT in later_sections[0]
    assert "▶ 当前定位章节" in later_sections[0]
    assert STOCK_C300_TEXT in later_sections[1]

    # Final audit: the UI phase only issued read-only GET refreshes to the
    # existing window endpoints plus one explicit memory load; no business
    # writes, resumes, planner/tool/attempt/run increments or memory writes.
    phase_requests = [
        (entry["method"], entry["path"]) for entry in harness.http_log[phase_start:]
    ]
    assert all(method == "GET" for method, _ in phase_requests)
    allowed_paths = {
        "/agent/session",
        "/agent/threads",
        f"/agent/threads/{thread_id}/runs",
        "/agent/memories",
    }
    assert all(path in allowed_paths for _, path in phase_requests)
    assert sum(1 for _, path in phase_requests if path == "/agent/memories") == 1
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
    assert _work_snapshot(harness) == baseline

    log_before_final = len(harness.http_log)
    final_runs = _runs(harness, thread_id)
    final_memory = _memory_api(harness, thread_id)
    assert len(harness.http_log) == log_before_final
    final_by_id = {row["run_id"]: row for row in final_runs}
    assert set(final_by_id) == {first_run, partial_run, third_run}
    for run_id, saved in saved_reports.items():
        assert final_by_id[run_id]["report"] == saved
    assert final_memory == memory_before
