"""EA-081: whitelisted inventory SKU prompt on memory source cards."""

from __future__ import annotations

from fastapi.testclient import TestClient
import httpx
import pytest

from enterprise_rag.apps.enterprise_agent import ui as workbench_ui

from test_comparison_rehearsal import (
    THRESHOLD_CAPTION,
    _submit,
)
from test_demo_rehearsal import (
    POLICY_PASSAGE,
    SALES_SECOND_TEXT,
    STOCK_C300_TEXT,
    _memory_api,
    _work_snapshot,
)
from test_memory_preview_links import _card_text
from test_overview_failure_rehearsal import OverviewFailureHarness
from test_workbench_api import (
    ANALYST_TOKEN as E2E_ANALYST_TOKEN,
    _FakeRedisFactory,
    _all_text,
    _click,
    _select,
)
from test_workbench_memory import (
    ANALYST_TOKEN,
    VIEWER_TOKEN,
    FakeWorkbenchAPI,
    _enter_token,
    _linked_report,
    _memory_item,
    _open_app,
    _report,
)
from test_workbench_overview_scope import (
    B200_SCOPE_NOTICE,
    B200_STOCK_TEXT,
    B200_THRESHOLD_CAPTION,
    C300_SCOPE_NOTICE,
)
from test_workbench_scenarios import _block_text, _section_blocks

THREAD = "thread-a"
OTHER_THREAD = "thread-b"
RUN_A = "run-a"
RUN_B = "run-b"
RUN_C = "run-c"
RUN_MISMATCH = "run-mismatch"
SKU_CAPTION_C300 = "库存查询商品：C300 · 仅表示请求范围，不代表销售归属或取数成功"
SKU_CAPTION_B200 = "库存查询商品：B200 · 仅表示请求范围，不代表销售归属或取数成功"
SKU_CAPTION_A100 = "库存查询商品：A100 · 仅表示请求范围，不代表销售归属或取数成功"


def _run(
    run_id: str, *, kind: str = "overview", day: str | None = "2026-06-02",
    region: str | None = "华南", sku: str | None = "C300",
    report_task_id: str | None = None, report: bool = True,
) -> dict:
    task = {"kind": kind, "question": "原始问题不得回显"}
    if day is not None:
        task["day"] = day
    if region is not None:
        task["region"] = region
    if sku is not None:
        task["sku"] = sku
    return {
        "run_id": run_id,
        "task": task,
        "report": (
            _linked_report(
                report_task_id or run_id, f"{run_id} 标题", f"{run_id} 正文",
                f"ev-{run_id}",
            )
            if report else None
        ),
    }


def _payload(*items: dict) -> dict:
    return {"working": [], "episodic": list(items), "semantic": []}


def _visible_memory_card(app, *, tier_label: str, caption: str):
    marker = f"**{tier_label} "
    matches = []
    for block in app.container:
        markdowns = [
            str(getattr(markdown, "value", ""))
            for markdown in getattr(block, "markdown", [])
        ]
        text = _block_text(block)
        if any(markdown.startswith(marker) for markdown in markdowns) and caption in text:
            matches.append(block)
    assert len(matches) == 1, (
        f"expected one {tier_label} card with caption {caption!r}, got {len(matches)}"
    )
    return matches[0]


def _click_card_locate(app, card):
    buttons = [button for button in card.button if button.label == "定位来源运行"]
    assert len(buttons) == 1, (
        f"expected one locate button in selected card, got {len(buttons)}"
    )
    buttons[0].click().run()
    return app


def _window_requests(harness, before: int, thread_id: str) -> list[tuple[str, str]]:
    return [
        (entry["method"], entry["path"])
        for entry in harness.http_log[before:]
    ]


def _expected_window(thread_id: str) -> list[tuple[str, str]]:
    return [
        ("GET", "/agent/session"),
        ("GET", "/agent/threads"),
        ("GET", f"/agent/threads/{thread_id}/runs"),
    ]


@pytest.fixture
def harness(monkeypatch):
    pytest.importorskip("langgraph.graph")
    import enterprise_rag.api.main as main_module

    monkeypatch.setattr(main_module, "Redis", _FakeRedisFactory)
    h = OverviewFailureHarness(monkeypatch)
    app = h.build_app()
    with TestClient(app) as client:
        h.client = client
        original = httpx.Client.request
        monkeypatch.setattr(httpx.Client, "request", h.redirect(original))
        try:
            yield h
        finally:
            h.memory_store.close()


def _open_analyst(harness):
    app = harness.open_app()
    app.text_input[0].input(E2E_ANALYST_TOKEN).run()
    assert not app.exception and not app.error
    _click(app, "载入演示制度")
    assert not app.exception and not app.error
    _click(app, "新建会话")
    assert not app.exception and not app.error
    return app


def test_source_sku_whitelists_structured_task_fields_without_echo():
    runs = [
        _run(RUN_A, kind="overview", sku="C300"),
        _run(RUN_B, kind="inventory", sku="B200"),
        _run(RUN_C, kind="sales", sku="A100"),
        _run("run-policy", kind="policy", sku="A100"),
        _run("run-missing-sku", kind="overview", sku=None),
        _run("run-invalid-sku", kind="overview", sku="D400:secret"),
        _run("run-wrong-type", kind="inventory", sku=123),
    ]
    window = workbench_ui._memory_window_runs(runs)

    assert workbench_ui._memory_source_sku(
        _memory_item("episodic", "摘要", thread_id=THREAD, run_id=RUN_A),
        THREAD, window,
    ) == "C300"
    assert workbench_ui._memory_source_sku(
        _memory_item("episodic", "摘要", thread_id=THREAD, run_id=RUN_B),
        THREAD, window,
    ) == "B200"
    for run_id in (RUN_C, "run-policy", "run-missing-sku", "run-invalid-sku", "run-wrong-type"):
        assert workbench_ui._memory_source_sku(
            _memory_item("episodic", "摘要", thread_id=THREAD, run_id=run_id),
            THREAD, window,
        ) is None
    assert workbench_ui._memory_source_sku(
        _memory_item("episodic", "摘要", thread_id=OTHER_THREAD, run_id=RUN_A),
        THREAD, window,
    ) is None
    assert workbench_ui._memory_source_sku(
        _memory_item("episodic", "摘要", thread_id=THREAD, run_id="run-missing"),
        THREAD, window,
    ) is None
    assert workbench_ui._memory_source_sku(
        {"run_id": RUN_A}, THREAD, window,
    ) is None

    # Original source label text stays unchanged; the SKU prompt is an adjacent caption.
    assert workbench_ui._memory_source_label(
        _memory_item("episodic", "摘要", thread_id=THREAD, run_id=RUN_A),
        THREAD, window, RUN_A,
    ) == (
        "来源报告：业务概览 · 2026-06-02 · 华南 · "
        "已加载窗口第 1 条 · 当前选中；仅可回查，不代表本轮采纳"
    )
    caption = workbench_ui._memory_source_sku_caption("C300")
    assert caption == SKU_CAPTION_C300
    assert "D400" not in caption and "secret" not in caption

    mismatch_runs = [_run(RUN_MISMATCH, report_task_id="other-task")]
    assert workbench_ui._memory_source_sku(
        _memory_item("episodic", "摘要", thread_id=THREAD, run_id=RUN_MISMATCH),
        THREAD, workbench_ui._memory_window_runs(mismatch_runs),
    ) is None


def test_apptest_overview_c300_b200_sku_prompt_distinguishes_and_returns(harness):
    app = _open_analyst(harness)
    thread_id = next(box for box in app.selectbox if box.label == "当前会话").value

    _submit(
        app, kind="overview", day="2026-06-02", region="华南", sku="C300",
        question="核对 2026-06-02 华南销售与 C300 库存，并引用盘点差异制度。",
    )
    assert not app.exception and not app.error
    c300_run = harness.requests("PUT")[-1]["path"].split("/")[5]

    _submit(
        app, kind="overview", day="2026-06-02", region="华南", sku="B200",
        question="核对 2026-06-02 华南销售与 B200 库存，并引用盘点差异制度。",
    )
    assert not app.exception and not app.error
    b200_run = harness.requests("PUT")[-1]["path"].split("/")[5]
    assert c300_run != b200_run

    # Both overview runs share kind/day/region, so the old label cannot tell them apart.
    b200_text = _all_text(app)
    assert B200_SCOPE_NOTICE in [caption.value for caption in app.caption]
    assert B200_STOCK_TEXT in b200_text
    assert B200_THRESHOLD_CAPTION in b200_text
    assert STOCK_C300_TEXT not in b200_text
    assert THRESHOLD_CAPTION not in b200_text
    assert SALES_SECOND_TEXT in b200_text
    assert next(box for box in app.selectbox if box.label == "会话记录").value == b200_run

    baseline = _work_snapshot(harness)
    assert baseline == {
        "puts": 2,
        "thread_posts": 1,
        "resumes": 0,
        "planner": 4,
        "tools": 6,
        "attempts": 6,
        "runs": 2,
    }
    memory_before = _memory_api(harness, thread_id)
    assert [item["run_id"] for item in memory_before["working"]] == [c300_run, b200_run]
    assert {item["run_id"] for item in memory_before["episodic"]} == {c300_run, b200_run}

    _click(app, "加载记忆")
    assert not app.exception and not app.error
    assert len(harness.requests("GET", "/agent/memories")) == 1
    assert not harness.requests("GET", "/agent/memories/context")

    loaded_text = _all_text(app)
    assert loaded_text.count(SKU_CAPTION_C300) == 2
    assert loaded_text.count(SKU_CAPTION_B200) == 2

    c300_label = (
        "来源报告：业务概览 · 2026-06-02 · 华南 · "
        "已加载窗口第 2 条 · 其他运行；仅可回查，不代表本轮采纳"
    )
    b200_label = (
        "来源报告：业务概览 · 2026-06-02 · 华南 · "
        "已加载窗口第 1 条 · 当前选中；仅可回查，不代表本轮采纳"
    )
    assert c300_label in loaded_text and b200_label in loaded_text

    episodic_c300 = _visible_memory_card(
        app, tier_label="情景记忆", caption=SKU_CAPTION_C300,
    )
    assert c300_label in _block_text(episodic_c300)
    assert STOCK_C300_TEXT in _block_text(episodic_c300)

    before_http = len(harness.http_log)
    _click_card_locate(app, episodic_c300)
    assert not app.exception and not app.error
    assert next(box for box in app.selectbox if box.label == "会话记录").value == c300_run
    assert workbench_ui.MEMORY_PENDING_RUN_KEY not in app.session_state
    assert _window_requests(harness, before_http, thread_id) == _expected_window(thread_id)

    c300_sections = "\n".join(_block_text(section) for section in _section_blocks(app))
    assert C300_SCOPE_NOTICE in [caption.value for caption in app.caption]
    assert STOCK_C300_TEXT in c300_sections
    assert THRESHOLD_CAPTION in c300_sections
    assert B200_STOCK_TEXT not in c300_sections
    assert B200_THRESHOLD_CAPTION not in c300_sections
    assert SALES_SECOND_TEXT in c300_sections
    assert B200_SCOPE_NOTICE not in [caption.value for caption in app.caption]
    assert _all_text(app).count(SKU_CAPTION_C300) == 2
    assert _all_text(app).count(SKU_CAPTION_B200) == 2
    c300_selected_label = c300_label.replace("其他运行", "当前选中")
    b200_other_label = b200_label.replace("当前选中", "其他运行")
    assert c300_selected_label in _all_text(app)
    assert b200_other_label in _all_text(app)

    working_b200 = _visible_memory_card(
        app, tier_label="工作记忆", caption=SKU_CAPTION_B200,
    )
    assert b200_other_label in _block_text(working_b200)

    before_http = len(harness.http_log)
    _click_card_locate(app, working_b200)
    assert not app.exception and not app.error
    assert next(box for box in app.selectbox if box.label == "会话记录").value == b200_run
    assert workbench_ui.MEMORY_PENDING_RUN_KEY not in app.session_state
    assert _window_requests(harness, before_http, thread_id) == _expected_window(thread_id)

    returned_sections = "\n".join(
        _block_text(section) for section in _section_blocks(app)
    )
    assert B200_SCOPE_NOTICE in [caption.value for caption in app.caption]
    assert B200_STOCK_TEXT in returned_sections
    assert B200_THRESHOLD_CAPTION in returned_sections
    assert STOCK_C300_TEXT not in returned_sections
    assert THRESHOLD_CAPTION not in returned_sections
    assert SALES_SECOND_TEXT in returned_sections
    assert C300_SCOPE_NOTICE not in [caption.value for caption in app.caption]
    returned_text = _all_text(app)
    assert b200_label in returned_text
    assert c300_label in returned_text

    assert len(harness.requests("GET", "/agent/memories")) == 1
    assert not harness.requests("GET", "/agent/memories/context")
    assert not harness.requests("POST", "/agent/tasks")
    assert _work_snapshot(harness) == baseline
    assert _memory_api(harness, thread_id) == memory_before

    response = harness.client.get(
        f"/agent/threads/{thread_id}/runs",
        headers={"Authorization": f"Bearer {E2E_ANALYST_TOKEN}"},
    )
    assert response.status_code == 200
    by_id = {row["run_id"]: row for row in response.json()}
    c300_report = by_id[c300_run]["report"]
    b200_report = by_id[b200_run]["report"]
    assert by_id[c300_run]["task"]["sku"] == "C300"
    assert by_id[b200_run]["task"]["sku"] == "B200"
    c300_inventory = next(
        item for item in c300_report["evidence"] if item["source_type"] == "api"
    )
    b200_inventory = next(
        item for item in b200_report["evidence"] if item["source_type"] == "api"
    )
    assert c300_inventory["endpoint"] == "/inventory/C300"
    assert b200_inventory["endpoint"] == "/inventory/B200"
    assert c300_inventory["evidence_id"] != b200_inventory["evidence_id"]
    assert {
        item["evidence_id"] for item in c300_report["evidence"]
    }.isdisjoint({item["evidence_id"] for item in b200_report["evidence"]})
    for report in (c300_report, b200_report):
        sales = next(
            item for item in report["evidence"] if item["source_type"] == "sql"
        )
        assert sales["parameters"] == {"day": "2026-06-02", "region": "华南"}
        assert sales["data"] == {
            "order_count": 1, "units": 6, "revenue_cents": 48000,
        }


def test_apptest_inventory_failure_sku_prompt_is_request_scope_only(harness):
    app = _open_analyst(harness)
    thread_id = next(box for box in app.selectbox if box.label == "当前会话").value
    harness.tools.fail_inventory = True

    _submit(
        app, kind="overview", day="2026-06-02", region="华南", sku="C300",
        question="核对 2026-06-02 华南销售与 C300 库存，并引用盘点差异制度。",
    )
    assert not app.exception and not app.error
    run_id = harness.requests("PUT")[-1]["path"].split("/")[5]
    report = harness.client.get(
        f"/agent/threads/{thread_id}/runs",
        headers={"Authorization": f"Bearer {E2E_ANALYST_TOKEN}"},
    ).json()[0]["report"]
    assert report["status"] == "partial"
    assert "inventory_status" in report["missing_tools"]

    failed_text = _all_text(app)
    assert not any(
        caption.value.startswith("口径提示：")
        for caption in app.caption
    )
    assert B200_THRESHOLD_CAPTION not in failed_text
    assert THRESHOLD_CAPTION not in failed_text

    baseline = _work_snapshot(harness)
    memory_before = _memory_api(harness, thread_id)
    _click(app, "加载记忆")
    assert not app.exception and not app.error
    assert len(harness.requests("GET", "/agent/memories")) == 1

    card = _visible_memory_card(app, tier_label="情景记忆", caption=SKU_CAPTION_C300)
    card_text = _block_text(card)
    assert "来源报告：业务概览 · 2026-06-02 · 华南" in card_text
    assert "库存查询商品：C300" in card_text
    assert "不代表销售归属或取数成功" in card_text
    assert "库存已核" not in card_text
    assert "安全库存对比" not in card_text
    assert "安全库存" not in card_text
    assert SALES_SECOND_TEXT in card_text
    assert POLICY_PASSAGE in card_text
    assert STOCK_C300_TEXT not in card_text

    before_http = len(harness.http_log)
    _click_card_locate(app, card)
    assert not app.exception and not app.error
    assert next(box for box in app.selectbox if box.label == "会话记录").value == run_id
    assert _window_requests(harness, before_http, thread_id) == _expected_window(thread_id)
    assert "库存依据缺失" in _all_text(app)
    assert not any(
        caption.value.startswith("口径提示：")
        for caption in app.caption
    )
    assert _work_snapshot(harness) == baseline
    assert _memory_api(harness, thread_id) == memory_before
    assert len(harness.requests("GET", "/agent/memories")) == 1


def test_apptest_no_report_mismatch_and_invalid_sku_never_claim_verified(monkeypatch):
    runs = [
        _run(RUN_A, kind="overview", sku="C300", report=False),
        _run(RUN_B, kind="inventory", sku="A100", report=False),
        _run(RUN_C, kind="sales", sku="C300"),
        _run(RUN_MISMATCH, kind="overview", sku="C300", report_task_id="other-task"),
    ]
    payload = _payload(
        _memory_item("episodic", "无报告概览摘要", memory_id="mem-a", thread_id=THREAD, run_id=RUN_A),
        _memory_item("episodic", "无报告库存摘要", memory_id="mem-b", thread_id=THREAD, run_id=RUN_B),
        _memory_item("episodic", "销售摘要", memory_id="mem-c", thread_id=THREAD, run_id=RUN_C),
        _memory_item("episodic", "错配摘要", memory_id="mem-m", thread_id=THREAD, run_id=RUN_MISMATCH),
    )
    fake = FakeWorkbenchAPI(
        threads_enabled=True, runs={THREAD: runs}, memories={ANALYST_TOKEN: payload},
    )
    app = _open_app(monkeypatch, fake)
    _enter_token(app, ANALYST_TOKEN)
    _click(app, "加载记忆")
    assert not app.exception and not app.error
    assert len(fake.memory_requests) == 1

    no_report_overview = _card_text(app, "情景记忆", 1)
    no_report_inventory = _card_text(app, "情景记忆", 2)
    sales_card = _card_text(app, "情景记忆", 3)
    mismatch_card = _card_text(app, "情景记忆", 4)

    assert "来源运行（尚未生成报告）：业务概览 · 2026-06-02 · 华南" in no_report_overview
    assert SKU_CAPTION_C300 in no_report_overview
    assert "来源报告" not in no_report_overview
    assert "库存已核" not in no_report_overview
    assert "安全库存" not in no_report_overview

    assert "来源运行（尚未生成报告）：库存快照 · 2026-06-02 · 华南" in no_report_inventory
    assert SKU_CAPTION_A100 in no_report_inventory
    assert "来源报告" not in no_report_inventory
    assert "库存已核" not in no_report_inventory

    assert "来源报告：销售汇总 · 2026-06-02 · 华南" in sales_card
    assert "库存查询商品" not in sales_card

    assert workbench_ui.MEMORY_LOCATE_BINDING_UNVERIFIED_CAPTION in mismatch_card
    assert "来源报告：" not in mismatch_card
    assert "库存查询商品" not in mismatch_card

    assert "原始问题不得回显" not in _all_text(app)

    # Only the two no-report locatable overview/inventory cards show SKU prompts.
    assert _all_text(app).count("库存查询商品") == 2


def test_apptest_invalid_sku_task_is_rejected_without_leak(monkeypatch):
    runs = [_run(RUN_A, kind="overview", sku="D400:secret")]
    payload = _payload(
        _memory_item("episodic", "无效摘要", memory_id="mem-i", thread_id=THREAD, run_id=RUN_A),
    )
    fake = FakeWorkbenchAPI(
        threads_enabled=True, runs={THREAD: runs}, memories={ANALYST_TOKEN: payload},
    )
    app = _open_app(monkeypatch, fake)
    _enter_token(app, ANALYST_TOKEN)
    assert not app.exception
    assert app.error
    assert "服务端运行记录格式无法确认" in _all_text(app)
    assert "库存查询商品" not in _all_text(app)
    assert "D400" not in _all_text(app) and "secret" not in _all_text(app)
    assert not fake.memory_requests


def test_apptest_identity_and_thread_switch_clear_sku_prompt(monkeypatch):
    runs_a = [
        _run(RUN_A, kind="overview", sku="C300"),
        _run(RUN_B, kind="inventory", sku="B200"),
    ]
    runs_b = [_run(RUN_C, kind="overview", sku="A100")]
    payload = _payload(
        _memory_item("working", "工作摘要", memory_id="mem-w", thread_id=THREAD, run_id=RUN_A),
        _memory_item("episodic", "概览摘要", memory_id="mem-a", thread_id=THREAD, run_id=RUN_A),
        _memory_item("episodic", "库存摘要", memory_id="mem-b", thread_id=THREAD, run_id=RUN_B),
    )
    fake = FakeWorkbenchAPI(
        threads_enabled=True,
        runs={THREAD: runs_a, OTHER_THREAD: runs_b},
        memories={ANALYST_TOKEN: payload},
    )
    app = _open_app(monkeypatch, fake)
    _enter_token(app, ANALYST_TOKEN)
    _click(app, "加载记忆")
    assert not app.exception and not app.error
    assert SKU_CAPTION_C300 in _all_text(app)
    assert SKU_CAPTION_B200 in _all_text(app)

    _select(app, "当前会话", OTHER_THREAD)
    assert not app.exception and not app.error
    switched_text = _all_text(app)
    assert "库存查询商品" not in switched_text
    assert workbench_ui.MEMORY_STATE_KEY not in app.session_state
    assert len(fake.memory_requests) == 1

    _click(app, "加载记忆")
    assert not app.exception and not app.error
    assert len(fake.memory_requests) == 2
    # Loaded memories for the old thread must not leak a SKU prompt into the new thread.
    assert "库存查询商品" not in _all_text(app)

    _select(app, "当前会话", THREAD)
    assert not app.exception and not app.error
    assert "库存查询商品" not in _all_text(app)
    assert workbench_ui.MEMORY_STATE_KEY not in app.session_state

    app.text_input[0].input(VIEWER_TOKEN).run()
    assert not app.exception and not app.error
    assert "库存查询商品" not in _all_text(app)
    assert "分析员" not in _all_text(app)

    app.text_input[0].input(ANALYST_TOKEN).run()
    assert not app.exception and not app.error
    assert "库存查询商品" not in _all_text(app)
    assert workbench_ui.MEMORY_STATE_KEY not in app.session_state
    assert len(fake.memory_requests) == 2
    assert not any(
        method in {"POST", "PUT", "PATCH", "DELETE"} and path.startswith("/agent/memories")
        for method, path in fake.requests
    )
