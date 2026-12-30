"""EA-082: report status captions on locatable memory source cards."""

from __future__ import annotations

from fastapi.testclient import TestClient
import httpx
import pytest

from enterprise_rag.apps.enterprise_agent import ui as workbench_ui
from enterprise_rag.apps.enterprise_agent.contracts import inventory_status
from enterprise_rag.apps.enterprise_agent.tools import ToolFailure

from test_comparison_rehearsal import THRESHOLD_CAPTION, _submit
from test_demo_rehearsal import (
    POLICY_PASSAGE,
    SALES_SECOND_TEXT,
    STOCK_C300_TEXT,
    _memory_api,
    _work_snapshot,
)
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
from test_workbench_overview_scope import C300_SCOPE_NOTICE
from test_workbench_scenarios import _block_text, _section_blocks

THREAD = "thread-a"
OTHER_THREAD = "thread-b"
RUN_A = "run-a"
RUN_B = "run-b"
RUN_C = "run-c"
RUN_D = "run-d"
SKU_CAPTION_C300 = "库存查询商品：C300 · 仅表示请求范围，不代表销售归属或取数成功"
COMPLETED_STATUS = (
    "来源报告状态：已完成 · 仅描述来源报告，不代表库存状态已确认或本轮采纳"
)
PARTIAL_INVENTORY_STATUS = (
    "来源报告状态：已取得部分结果（缺少依据：库存快照） · "
    "仅描述来源报告，不代表库存状态已确认或本轮采纳"
)
PARTIAL_SALES_STATUS = (
    "来源报告状态：已取得部分结果（缺少依据：销售汇总） · "
    "仅描述来源报告，不代表库存状态已确认或本轮采纳"
)
PARTIAL_POLICY_STATUS = (
    "来源报告状态：已取得部分结果（缺少依据：仓库制度） · "
    "仅描述来源报告，不代表库存状态已确认或本轮采纳"
)
PARTIAL_UNKNOWN_STATUS = (
    "来源报告状态：已取得部分结果（缺少依据：未知工具） · "
    "仅描述来源报告，不代表库存状态已确认或本轮采纳"
)


def _run(
    run_id: str, *, report: dict | None = None, day: str = "2026-06-02",
    region: str = "华南", sku: str = "C300",
) -> dict:
    return {
        "run_id": run_id,
        "task": {
            "kind": "overview", "question": "原始问题不得回显",
            "day": day, "region": region, "sku": sku,
        },
        "report": report,
    }


def _partial_report(run_id: str, missing_tools: list) -> dict:
    report = _report(run_id)
    report.update({
        "status": "partial",
        "stop_reason": "missing_evidence",
        "missing_tools": list(missing_tools),
    })
    return report


def _payload(*items: dict) -> dict:
    return {"working": [], "episodic": list(items), "semantic": []}


def _window_requests(harness, before: int) -> list[tuple[str, str]]:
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


def _card(app, *, tier_label: str, status_caption: str, sku_caption: str):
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
            and status_caption in text
            and sku_caption in text
        ):
            matches.append(block)
    assert len(matches) == 1, (
        f"expected one {tier_label} card with {status_caption!r} and "
        f"{sku_caption!r}, got {len(matches)}"
    )
    return matches[0]


def _click_card_locate(app, card):
    buttons = [button for button in card.button if button.label == "定位来源运行"]
    assert len(buttons) == 1, (
        f"expected one locate button in selected card, got {len(buttons)}"
    )
    buttons[0].click().run()
    return app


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


def _persistent_inventory_timeout(harness, monkeypatch) -> dict:
    original_execute = harness.tools.execute
    state = {"enabled": False}

    def execute(params):
        if state["enabled"] and isinstance(params, inventory_status):
            raise ToolFailure("inventory_timeout")
        return original_execute(params)

    monkeypatch.setattr(harness.tools, "execute", execute)
    return state


def test_report_status_mapping_is_whitelisted_and_safe():
    window = workbench_ui._memory_window_runs([
        _run(RUN_A, report=_report(RUN_A)),
        _run(RUN_B, report=_partial_report(RUN_B, ["inventory_status"])),
        _run(RUN_C, report=_partial_report(RUN_C, ["sales_summary"])),
        _run(RUN_D, report=_partial_report(RUN_D, ["warehouse_policy"])),
        _run("run-unknown", report=_partial_report("run-unknown", ["secret-tool"])),
        _run("run-unknown-status", report={
            **_report("run-unknown-status"), "status": "mystery",
        }),
        _run("run-corrupt-missing", report={
            **_report("run-corrupt-missing"), "status": "partial",
            "missing_tools": "inventory_status",
        }),
        _run("run-no-report", report=None),
        _run("run-mismatch", report=_linked_report("other-task", "标题", "正文")),
    ])
    episodic = _memory_item("episodic", "摘要", thread_id=THREAD)

    def status(run_id: str, *, thread_id: str = THREAD) -> str | None:
        return workbench_ui._memory_source_report_status(
            {**episodic, "run_id": run_id}, thread_id, window,
        )

    assert status(RUN_A) == COMPLETED_STATUS
    assert status(RUN_B) == PARTIAL_INVENTORY_STATUS
    assert status(RUN_C) == PARTIAL_SALES_STATUS
    assert status(RUN_D) == PARTIAL_POLICY_STATUS
    assert status("run-unknown") == PARTIAL_UNKNOWN_STATUS
    assert "secret-tool" not in status("run-unknown")
    assert status("run-unknown-status") == (
        "来源报告状态：状态未知 · 仅描述来源报告，不代表库存状态已确认或本轮采纳"
    )
    assert status("run-corrupt-missing") == (
        "来源报告状态：已取得部分结果 · 仅描述来源报告，不代表库存状态已确认或本轮采纳"
    )
    assert status("run-no-report") is None
    assert status("run-mismatch") is None
    assert status(RUN_A, thread_id=OTHER_THREAD) is None
    assert status("run-missing") is None
    assert workbench_ui._memory_source_report_status(
        {"run_id": RUN_A}, THREAD, window,
    ) is None

    duplicated = workbench_ui._memory_window_runs([
        _run(RUN_A, report=_report(RUN_A)),
        _run(RUN_A, report=_report(RUN_A)),
    ])
    assert workbench_ui._memory_source_report_status(
        {**episodic, "run_id": RUN_A}, THREAD, duplicated,
    ) is None


def test_apptest_complete_and_timeout_partial_switch_isolates_old_report(
    harness, monkeypatch,
):
    timeout_state = _persistent_inventory_timeout(harness, monkeypatch)
    app = _open_analyst(harness)
    thread_id = next(box for box in app.selectbox if box.label == "当前会话").value

    question = "核对 2026-06-02 华南销售与 C300 库存，并引用盘点差异制度。"
    _submit(
        app, kind="overview", day="2026-06-02", region="华南", sku="C300",
        question=question,
    )
    assert not app.exception and not app.error
    complete_run = harness.requests("PUT")[-1]["path"].split("/")[5]
    assert STOCK_C300_TEXT in _all_text(app)

    timeout_state["enabled"] = True
    _submit(
        app, kind="overview", day="2026-06-02", region="华南", sku="C300",
        question=question,
    )
    assert not app.exception and not app.error
    partial_run = harness.requests("PUT")[-1]["path"].split("/")[5]
    assert complete_run != partial_run
    assert next(box for box in app.selectbox if box.label == "会话记录").value == partial_run

    runs = harness.client.get(
        f"/agent/threads/{thread_id}/runs",
        headers={"Authorization": f"Bearer {E2E_ANALYST_TOKEN}"},
    ).json()
    by_id = {row["run_id"]: row for row in runs}
    assert set(by_id) == {complete_run, partial_run}
    assert by_id[complete_run]["task"]["sku"] == "C300"
    assert by_id[partial_run]["task"]["sku"] == "C300"
    assert by_id[complete_run]["report"]["status"] == "completed"
    assert by_id[partial_run]["report"]["status"] == "partial"
    assert by_id[partial_run]["report"]["missing_tools"] == ["inventory_status"]
    assert all(
        step["code"] == "inventory_timeout"
        for step in by_id[partial_run]["report"]["audit"]
        if step["tool"] == "inventory_status"
    )

    partial_text = _all_text(app)
    assert "已取得部分结果" in partial_text
    assert STOCK_C300_TEXT not in partial_text
    assert THRESHOLD_CAPTION not in partial_text

    baseline = _work_snapshot(harness)
    memory_before = _memory_api(harness, thread_id)
    _click(app, "加载记忆")
    assert not app.exception and not app.error
    assert len(harness.requests("GET", "/agent/memories")) == 1
    assert not harness.requests("GET", "/agent/memories/context")

    loaded_text = _all_text(app)
    assert loaded_text.count(COMPLETED_STATUS) == 2
    assert loaded_text.count(PARTIAL_INVENTORY_STATUS) == 2
    assert loaded_text.count(SKU_CAPTION_C300) == 4

    # Starting on the partial run, locate the complete source via episodic memory.
    complete_card = _card(
        app, tier_label="情景记忆", status_caption=COMPLETED_STATUS,
        sku_caption=SKU_CAPTION_C300,
    )
    assert "其他运行" in _block_text(complete_card)
    before_http = len(harness.http_log)
    _click_card_locate(app, complete_card)
    assert not app.exception and not app.error
    assert next(box for box in app.selectbox if box.label == "会话记录").value == complete_run
    assert workbench_ui.MEMORY_PENDING_RUN_KEY not in app.session_state
    assert _window_requests(harness, before_http) == _expected_window(thread_id)

    complete_sections = "\n".join(_block_text(section) for section in _section_blocks(app))
    assert STOCK_C300_TEXT in complete_sections
    assert THRESHOLD_CAPTION in complete_sections
    assert SALES_SECOND_TEXT in complete_sections
    assert POLICY_PASSAGE in complete_sections
    assert C300_SCOPE_NOTICE in [caption.value for caption in app.caption]

    # Set a report focus on the complete run, then return to the partial source.
    focus_buttons = [button for button in app.button if button.label == "定位对应章节"]
    assert focus_buttons
    focus_buttons[0].click().run()
    assert not app.exception and not app.error
    assert "▶ 当前定位章节" in [caption.value for caption in app.caption]
    assert any(
        isinstance(key, str) and key.startswith("section-focus-")
        for key in app.session_state.keys()
    )

    partial_card = _card(
        app, tier_label="工作记忆", status_caption=PARTIAL_INVENTORY_STATUS,
        sku_caption=SKU_CAPTION_C300,
    )
    assert "其他运行" in _block_text(partial_card)
    before_http = len(harness.http_log)
    _click_card_locate(app, partial_card)
    assert not app.exception and not app.error
    assert next(box for box in app.selectbox if box.label == "会话记录").value == partial_run
    assert workbench_ui.MEMORY_PENDING_RUN_KEY not in app.session_state
    assert _window_requests(harness, before_http) == _expected_window(thread_id)

    returned_sections = [_block_text(section) for section in _section_blocks(app)]
    returned_text = "\n".join(returned_sections)
    assert len(returned_sections) == 2
    assert SALES_SECOND_TEXT in returned_text
    assert POLICY_PASSAGE in returned_text
    assert STOCK_C300_TEXT not in returned_text
    assert THRESHOLD_CAPTION not in returned_text
    assert "库存依据缺失" in _all_text(app)
    assert C300_SCOPE_NOTICE not in [caption.value for caption in app.caption]
    assert "▶ 当前定位章节" not in [caption.value for caption in app.caption]
    assert all(expander.label != "库存 HTTP API" for expander in app.expander)
    leftover_focus = [
        key for key in app.session_state.keys()
        if isinstance(key, str) and key.startswith(("section-focus-", "trace-nav-"))
    ]
    assert not leftover_focus, leftover_focus

    returned_all = _all_text(app)
    assert returned_all.count(COMPLETED_STATUS) == 2
    assert returned_all.count(PARTIAL_INVENTORY_STATUS) == 2
    assert "来源报告：业务概览 · 2026-06-02 · 华南 · 已加载窗口第 1 条 · 当前选中" in returned_all
    assert "来源报告：业务概览 · 2026-06-02 · 华南 · 已加载窗口第 2 条 · 其他运行" in returned_all

    assert _work_snapshot(harness) == baseline
    assert _memory_api(harness, thread_id) == memory_before
    assert len(harness.requests("GET", "/agent/memories")) == 1
    assert not harness.requests("GET", "/agent/memories/context")
    assert not harness.requests("POST", "/agent/tasks")
    assert not [entry for entry in harness.requests("POST") if entry["path"].endswith("/resume")]
    assert not any(
        entry["method"] in {"POST", "PUT", "PATCH", "DELETE"}
        and entry["path"].startswith("/agent/memories")
        for entry in harness.http_log
    )


def test_apptest_non_inventory_missing_no_report_and_ownership_anomalies(monkeypatch):
    runs = [
        _run(RUN_A, report=_linked_report(RUN_A, "完整标题", "完整正文")),
        _run(RUN_B, report=_partial_report(RUN_B, ["sales_summary"])),
        _run(RUN_C, report=None),
        _run(RUN_D, report=_linked_report("other-task", "错配标题", "错配正文")),
    ]
    payload = _payload(
        _memory_item("episodic", "完整摘要", memory_id="mem-a", thread_id=THREAD, run_id=RUN_A),
        _memory_item("episodic", "缺销售摘要", memory_id="mem-b", thread_id=THREAD, run_id=RUN_B),
        _memory_item("episodic", "无报告摘要", memory_id="mem-c", thread_id=THREAD, run_id=RUN_C),
        _memory_item("episodic", "错配摘要", memory_id="mem-d", thread_id=THREAD, run_id=RUN_D),
        _memory_item(
            "episodic", "跨线程摘要", memory_id="mem-x", thread_id=OTHER_THREAD, run_id=RUN_A,
        ),
        _memory_item(
            "episodic", "窗口外摘要", memory_id="mem-y", thread_id=THREAD,
            run_id="run-not-in-window",
        ),
    )
    fake = FakeWorkbenchAPI(
        threads_enabled=True, runs={THREAD: runs}, memories={ANALYST_TOKEN: payload},
    )
    app = _open_app(monkeypatch, fake)
    _enter_token(app, ANALYST_TOKEN)
    _click(app, "加载记忆")
    assert not app.exception and not app.error
    assert len(fake.memory_requests) == 1

    cards = [
        _block_text(block) for block in app.container
        if any(
            str(getattr(markdown, "value", "")).startswith("**情景记忆 ")
            for markdown in getattr(block, "markdown", [])
        )
    ]
    assert len(cards) == 6
    by_content = {}
    for card in cards:
        for marker in ("完整摘要", "缺销售摘要", "无报告摘要", "错配摘要", "跨线程摘要", "窗口外摘要"):
            if marker in card:
                by_content[marker] = card

    assert COMPLETED_STATUS in by_content["完整摘要"]
    assert PARTIAL_SALES_STATUS in by_content["缺销售摘要"]
    assert "库存快照" not in by_content["缺销售摘要"]
    assert "缺少依据：销售汇总" in by_content["缺销售摘要"]

    assert "来源运行（尚未生成报告）：业务概览 · 2026-06-02 · 华南" in by_content["无报告摘要"]
    assert "来源报告状态" not in by_content["无报告摘要"]
    assert "来源报告：" not in by_content["无报告摘要"]

    assert workbench_ui.MEMORY_LOCATE_BINDING_UNVERIFIED_CAPTION in by_content["错配摘要"]
    assert "来源报告状态" not in by_content["错配摘要"]
    assert "来源报告：" not in by_content["错配摘要"]

    assert "来源不属于当前会话，不可跨会话定位。" in by_content["跨线程摘要"]
    assert "来源报告状态" not in by_content["跨线程摘要"]
    assert "来源报告：" not in by_content["跨线程摘要"]

    assert "来源运行无法确认，未提供定位入口。" in by_content["窗口外摘要"]
    assert "来源报告状态" not in by_content["窗口外摘要"]

    assert "原始问题不得回显" not in _all_text(app)

    # Switching identity clears loaded memories and every report-status caption.
    app.text_input[0].input(VIEWER_TOKEN).run()
    assert not app.exception and not app.error
    assert "来源报告状态" not in _all_text(app)
    assert workbench_ui.MEMORY_STATE_KEY not in app.session_state
    assert len(fake.memory_requests) == 1
