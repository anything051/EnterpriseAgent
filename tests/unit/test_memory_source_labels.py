"""EA-076: verified, whitelisted source labels for memory locate entries."""

from __future__ import annotations

from fastapi.testclient import TestClient
import httpx
import pytest

from enterprise_rag.apps.enterprise_agent import ui as workbench_ui

from test_demo_rehearsal import (
    POLICY_PASSAGE,
    SALES_FIRST_TEXT,
    SALES_SECOND_TEXT,
    STOCK_C300_TEXT,
    _memory_api,
    _work_snapshot,
)
from test_memory_locate_window import LocateWindowAPI
from test_memory_preview_links import _card_text
from test_memory_trace_rehearsal import (
    FIRST_QUESTION,
    _assert_read_only,
    _button_labels,
    _click_key,
    _prepare_two_runs,
    _selected_record,
    _thread_id,
)
from test_overview_failure_rehearsal import OverviewFailureHarness, _runs
from test_workbench_api import (
    _FakeRedisFactory,
    _all_text as _real_all_text,
    _select,
)
from test_workbench_scenarios import _block_text, _section_blocks
from test_workbench_memory import (
    ANALYST_TOKEN,
    VIEWER_TOKEN,
    FakeWorkbenchAPI,
    _all_text,
    _assert_no_memory_writes,
    _click,
    _enter_token,
    _linked_report,
    _memory_item,
    _open_app,
    _report,
)

THREAD = "thread-a"
OTHER_THREAD = "thread-b"
RUN_A = "run-a"
RUN_B = "run-b"
RUN_C = "run-c"
SELECTED_LABEL = "当前选中"
OTHER_LABEL = "其他运行"
ADOPTION_BOUNDARY = "仅可回查，不代表本轮采纳"


def _run(
    run_id: str, *, kind: str = "overview", day: str | None = "2026-06-01",
    region: str | None = "华东", report_task_id: str | None = None,
    report: bool = True,
) -> dict:
    task = {"kind": kind, "question": "原始问题不得回显"}
    if day is not None:
        task["day"] = day
    if region is not None:
        task["region"] = region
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


def _current_run_box(app):
    return next(box for box in app.selectbox if box.label == "会话记录")


def _locate_buttons(app):
    return [button for button in app.button if button.label == "定位来源运行"]


def _visible_memory_card(app, *, tier_label: str, summary: str, label: str):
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
            and summary in text
            and label in text
        ):
            matches.append(block)
    assert len(matches) == 1, (
        f"expected one visible {tier_label} card for {summary!r} with label "
        f"{label!r}, got {len(matches)}"
    )
    return matches[0]


def _click_card_locate(app, card):
    buttons = [button for button in card.button if button.label == "定位来源运行"]
    assert len(buttons) == 1, (
        f"expected one locate button in selected card, got {len(buttons)}"
    )
    buttons[0].click().run()
    return app


def _assert_read_only_requests(fake: FakeWorkbenchAPI, before: int) -> None:
    new_requests = fake.requests[before:]
    assert all(method == "GET" for method, _ in new_requests)
    assert not any(
        path.startswith(("/agent/tasks", "/agent/sources/"))
        or path.endswith("/resume")
        for _, path in new_requests
    )


@pytest.fixture
def rehearsal_harness(monkeypatch):
    pytest.importorskip("langgraph.graph")
    import enterprise_rag.api.main as main_module

    monkeypatch.setattr(main_module, "Redis", _FakeRedisFactory)
    harness = OverviewFailureHarness(monkeypatch)
    app = harness.build_app()
    with TestClient(app, raise_server_exceptions=False) as client:
        harness.client = client
        original = httpx.Client.request
        monkeypatch.setattr(httpx.Client, "request", harness.redirect(original))
        try:
            yield harness
        finally:
            harness.memory_store.close()


def test_source_label_whitelists_fields_and_distinguishes_window_order():
    runs = [
        _run(RUN_A, kind="overview", day="2026-06-02", region="华南"),
        _run(RUN_B, kind="sales", day="2026-06-01", region="华东"),
    ]
    window = workbench_ui._memory_window_runs(runs)

    current = workbench_ui._memory_source_label(
        _memory_item("episodic", "相同摘要", thread_id=THREAD, run_id=RUN_A),
        THREAD, window, RUN_A,
    )
    other = workbench_ui._memory_source_label(
        _memory_item("episodic", "相同摘要", thread_id=THREAD, run_id=RUN_B),
        THREAD, window, RUN_A,
    )

    assert current == (
        "来源报告：业务概览 · 2026-06-02 · 华南 · "
        "已加载窗口第 1 条 · 当前选中；仅可回查，不代表本轮采纳"
    )
    assert other == (
        "来源报告：销售汇总 · 2026-06-01 · 华东 · "
        "已加载窗口第 2 条 · 其他运行；仅可回查，不代表本轮采纳"
    )


def test_source_label_degrades_missing_or_invalid_fields_without_echo():
    runs = [{
        "run_id": RUN_A,
        "task": {
            "kind": "overview:secret-kind",
            "day": "2026-06-03:secret-day",
            "region": "秘密区域",
            "question": "原始问题秘密载荷",
        },
        "report": _report(RUN_A),
    }]
    window = workbench_ui._memory_window_runs(runs)
    label = workbench_ui._memory_source_label(
        _memory_item("episodic", "摘要", thread_id=THREAD, run_id=RUN_A),
        THREAD, window, None,
    )

    assert label == (
        "来源报告：未知任务 · 日期未知 · 区域未知 · "
        "已加载窗口第 1 条 · 其他运行；仅可回查，不代表本轮采纳"
    )
    for hidden in ("secret-kind", "secret-day", "秘密区域", "原始问题秘密载荷"):
        assert hidden not in label

    missing_runs = [{
        "run_id": RUN_B,
        "task": {"kind": "sales"},
        "report": _report(RUN_B),
    }]
    missing_label = workbench_ui._memory_source_label(
        _memory_item("episodic", "摘要", thread_id=THREAD, run_id=RUN_B),
        THREAD, workbench_ui._memory_window_runs(missing_runs), None,
    )
    assert missing_label == (
        "来源报告：销售汇总 · 日期未知 · 区域未知 · "
        "已加载窗口第 1 条 · 其他运行；仅可回查，不代表本轮采纳"
    )

    no_report_missing_runs = [{
        "run_id": RUN_C,
        "task": {"kind": "sales", "day": "not-a-day", "region": "秘密区域"},
        "report": None,
    }]
    no_report_missing_label = workbench_ui._memory_source_label(
        _memory_item("episodic", "摘要", thread_id=THREAD, run_id=RUN_C),
        THREAD, workbench_ui._memory_window_runs(no_report_missing_runs), None,
    )
    assert no_report_missing_label == (
        "来源运行（尚未生成报告）：销售汇总 · 日期未知 · 区域未知 · "
        "已加载窗口第 1 条 · 其他运行；仅可回查，不代表本轮采纳"
    )
    assert "来源报告" not in no_report_missing_label
    for hidden in ("not-a-day", "秘密区域"):
        assert hidden not in no_report_missing_label

    mismatch_missing_runs = [{
        "run_id": RUN_C,
        "task": {"kind": "sales"},
        "report": _report("other-task"),
    }]
    assert workbench_ui._memory_source_label(
        _memory_item("episodic", "摘要", thread_id=THREAD, run_id=RUN_C),
        THREAD, workbench_ui._memory_window_runs(mismatch_missing_runs), None,
    ) is None

    mismatch_runs = [_run(RUN_C, report_task_id="other-task")]
    assert workbench_ui._memory_source_label(
        _memory_item("episodic", "摘要", thread_id=THREAD, run_id=RUN_C),
        THREAD, workbench_ui._memory_window_runs(mismatch_runs), None,
    ) is None
    assert workbench_ui._memory_source_label(
        _memory_item("episodic", "摘要", thread_id=OTHER_THREAD, run_id=RUN_A),
        THREAD, window, None,
    ) is None
    assert workbench_ui._memory_source_label(
        _memory_item("episodic", "摘要", thread_id=THREAD, run_id="run-missing"),
        THREAD, window, None,
    ) is None


def test_source_label_no_report_keeps_locate_label_and_excludes_ambiguity():
    runs = [
        _run(RUN_A, report=False),
        _run(RUN_B, report_task_id="other-task"),
        _run(RUN_C, report=False),
        _run(RUN_C, kind="sales", report=False),
    ]
    locatable, mismatched = workbench_ui._history_run_binding_sets(runs)
    window = workbench_ui._memory_window_runs(runs)

    assert locatable == {RUN_A}
    assert mismatched == {RUN_B}
    assert RUN_C not in window
    label = workbench_ui._memory_source_label(
        _memory_item("episodic", "无报告摘要", thread_id=THREAD, run_id=RUN_A),
        THREAD, window, RUN_A,
    )
    assert label == (
        "来源运行（尚未生成报告）：业务概览 · 2026-06-01 · 华东 · "
        "已加载窗口第 1 条 · 当前选中；仅可回查，不代表本轮采纳"
    )
    assert "来源报告" not in label
    assert workbench_ui._memory_source_label(
        _memory_item("episodic", "错配摘要", thread_id=THREAD, run_id=RUN_B),
        THREAD, window, RUN_A,
    ) is None
    assert workbench_ui._memory_source_label(
        _memory_item("episodic", "歧义摘要", thread_id=THREAD, run_id=RUN_C),
        THREAD, window, RUN_A,
    ) is None


def test_duplicate_run_ids_are_not_locatable_or_labeled():
    runs = [
        _run(RUN_A),
        _run(RUN_B),
        _run(RUN_B, kind="sales"),
        _run(RUN_C, report_task_id="other-task"),
        _run("run-d", report=False),
    ]
    locatable, mismatched = workbench_ui._history_run_binding_sets(runs)
    window = workbench_ui._memory_window_runs(runs)

    assert locatable == {RUN_A, "run-d"}
    assert mismatched == {RUN_C}
    assert RUN_B not in window
    assert workbench_ui._memory_source_label(
        _memory_item("episodic", "摘要", thread_id=THREAD, run_id=RUN_B),
        THREAD, window, RUN_A,
    ) is None


def test_apptest_labels_distinguish_same_summary_and_selected_run(monkeypatch):
    runs = [
        _run(RUN_A, kind="overview", day="2026-06-02", region="华南"),
        _run(RUN_B, kind="sales", day="2026-06-01", region="华东"),
    ]
    payload = {
        "working": [
            _memory_item(
                "working", "相同摘要", memory_id="mem-w-b",
                thread_id=THREAD, run_id=RUN_B,
            ),
        ],
        "episodic": [
            _memory_item(
                "episodic", "相同摘要", memory_id="mem-e-a",
                thread_id=THREAD, run_id=RUN_A,
            ),
            _memory_item(
                "episodic", "相同摘要", memory_id="mem-e-b",
                thread_id=THREAD, run_id=RUN_B,
            ),
        ],
        "semantic": [],
    }
    fake = FakeWorkbenchAPI(
        threads_enabled=True, runs={THREAD: runs}, memories={ANALYST_TOKEN: payload},
    )
    app = _open_app(monkeypatch, fake)
    _enter_token(app, ANALYST_TOKEN)
    _click(app, "加载记忆")
    assert not app.exception and not app.error

    working_other = (
        "来源报告：销售汇总 · 2026-06-01 · 华东 · "
        "已加载窗口第 2 条 · 其他运行；仅可回查，不代表本轮采纳"
    )
    episodic_current = (
        "来源报告：业务概览 · 2026-06-02 · 华南 · "
        "已加载窗口第 1 条 · 当前选中；仅可回查，不代表本轮采纳"
    )
    working_card = _visible_memory_card(
        app, tier_label="工作记忆", summary="相同摘要", label=working_other,
    )
    _visible_memory_card(
        app, tier_label="情景记忆", summary="相同摘要", label=episodic_current,
    )
    _visible_memory_card(
        app, tier_label="情景记忆", summary="相同摘要", label=working_other,
    )
    assert "相同摘要" in _block_text(working_card)
    assert len(_locate_buttons(app)) == 3

    requests_before = len(fake.requests)
    _click_card_locate(app, working_card)
    assert not app.exception and not app.error
    assert _current_run_box(app).value == RUN_B
    assert workbench_ui.MEMORY_PENDING_RUN_KEY not in app.session_state
    assert len(fake.memory_requests) == 1
    working_selected = (
        "来源报告：销售汇总 · 2026-06-01 · 华东 · "
        "已加载窗口第 2 条 · 当前选中；仅可回查，不代表本轮采纳"
    )
    episodic_other = (
        "来源报告：业务概览 · 2026-06-02 · 华南 · "
        "已加载窗口第 1 条 · 其他运行；仅可回查，不代表本轮采纳"
    )
    _visible_memory_card(
        app, tier_label="工作记忆", summary="相同摘要", label=working_selected,
    )
    _visible_memory_card(
        app, tier_label="情景记忆", summary="相同摘要", label=episodic_other,
    )
    _visible_memory_card(
        app, tier_label="情景记忆", summary="相同摘要", label=working_selected,
    )
    _assert_read_only_requests(fake, requests_before)
    _assert_no_memory_writes(fake)


def test_apptest_mismatch_cross_session_and_missing_fields_never_mislabel(monkeypatch):
    runs = [
        _run(RUN_A, kind="overview", day="2026-06-02", region="华南"),
        _run(RUN_B, kind="sales", report_task_id="other-task"),
        _run(RUN_C, kind="inventory", day=None, region=None, report=False),
    ]
    payload = _payload(
        _memory_item(
            "episodic", "错配报告摘要", memory_id="mem-mismatch",
            thread_id=THREAD, run_id=RUN_B,
        ),
        _memory_item(
            "episodic", "跨会话摘要", memory_id="mem-cross",
            thread_id=OTHER_THREAD, run_id=RUN_A,
        ),
        _memory_item(
            "episodic", "缺字段摘要", memory_id="mem-missing",
            thread_id=THREAD, run_id=RUN_C,
        ),
        _memory_item(
            "episodic", "当前选中摘要", memory_id="mem-current",
            thread_id=THREAD, run_id=RUN_A,
        ),
    )
    fake = FakeWorkbenchAPI(
        threads_enabled=True, runs={THREAD: runs}, memories={ANALYST_TOKEN: payload},
    )
    app = _open_app(monkeypatch, fake)
    _enter_token(app, ANALYST_TOKEN)
    _click(app, "加载记忆")
    assert not app.exception and not app.error

    mismatch_card = _card_text(app, "情景记忆", 1)
    cross_card = _card_text(app, "情景记忆", 2)
    missing_card = _card_text(app, "情景记忆", 3)
    current_card = _card_text(app, "情景记忆", 4)
    assert workbench_ui.MEMORY_LOCATE_BINDING_UNVERIFIED_CAPTION in mismatch_card
    assert "来源报告：" not in mismatch_card
    assert "来源不属于当前会话，不可跨会话定位。" in cross_card
    assert "来源报告：" not in cross_card
    assert (
        "来源运行（尚未生成报告）：库存快照 · 日期未知 · 区域未知 · "
        "已加载窗口第 3 条 · 其他运行；仅可回查，不代表本轮采纳"
    ) in missing_card
    assert "来源报告" not in missing_card
    assert (
        "来源报告：业务概览 · 2026-06-02 · 华南 · "
        "已加载窗口第 1 条 · 当前选中；仅可回查，不代表本轮采纳"
    ) in current_card
    assert len(_locate_buttons(app)) == 2
    assert "原始问题不得回显" not in _all_text(app)

    _click_key(app, "memory-locate-episodic-3")
    assert not app.exception and not app.error
    assert _current_run_box(app).value == RUN_C
    assert "这次任务尚未生成报告" in _all_text(app)
    assert workbench_ui.MEMORY_PENDING_RUN_KEY not in app.session_state
    assert len(fake.memory_requests) == 1
    _assert_no_memory_writes(fake)


def test_apptest_window_eviction_removes_old_label_and_pending_locate(monkeypatch):
    runs = [
        _run(RUN_A, kind="overview", day="2026-06-02", region="华南"),
        _run(RUN_B, kind="sales", day="2026-06-01", region="华东"),
    ]
    fake = LocateWindowAPI(
        threads_enabled=True,
        runs={THREAD: runs},
        memories={ANALYST_TOKEN: _payload(_memory_item(
            "episodic", "目标移出摘要", thread_id=THREAD, run_id=RUN_B,
        ))},
    )
    app = _open_app(monkeypatch, fake)
    _enter_token(app, ANALYST_TOKEN)
    _click(app, "加载记忆")
    assert not app.exception and not app.error
    assert "已加载窗口第 2 条 · 其他运行" in _card_text(app, "情景记忆", 1)

    requests_before = len(fake.requests)
    fake.arm_runs_mutation_on_next_rerun(
        lambda: fake.runs.__setitem__(THREAD, [runs[0]])
    )
    _click_key(app, "memory-locate-episodic-1")
    assert not app.exception and not app.error

    text = _all_text(app)
    assert workbench_ui.MEMORY_LOCATE_UNAVAILABLE_WARNING in text
    assert "已加载窗口第 2 条 · 其他运行" not in text
    assert _current_run_box(app).value == RUN_A
    assert _locate_buttons(app) == []
    assert workbench_ui.MEMORY_PENDING_RUN_KEY not in app.session_state
    assert len(fake.memory_requests) == 1
    _assert_read_only_requests(fake, requests_before)
    _assert_no_memory_writes(fake)


def test_apptest_thread_and_identity_switch_clear_source_labels(monkeypatch):
    runs = {
        THREAD: [_run(RUN_A, kind="overview", day="2026-06-02", region="华南")],
        OTHER_THREAD: [_run(RUN_B, kind="sales", day="2026-06-01", region="华东")],
    }
    payload = _payload(_memory_item(
        "episodic", "当前会话摘要", thread_id=THREAD, run_id=RUN_A,
    ))
    fake = FakeWorkbenchAPI(
        threads_enabled=True, runs=runs, memories={ANALYST_TOKEN: payload},
    )
    app = _open_app(monkeypatch, fake)
    _enter_token(app, ANALYST_TOKEN)
    _click(app, "加载记忆")
    assert not app.exception and not app.error
    assert "已加载窗口第 1 条 · 当前选中" in _card_text(app, "情景记忆", 1)

    app.session_state[workbench_ui.MEMORY_PENDING_RUN_KEY] = {
        "identity": "stale", "thread": THREAD, "run_id": RUN_A,
    }
    thread_box = next(box for box in app.selectbox if box.label == "当前会话")
    thread_box.select(OTHER_THREAD).run()
    assert not app.exception and not app.error
    assert workbench_ui.MEMORY_PENDING_RUN_KEY not in app.session_state
    assert "来源报告：" not in _all_text(app)
    assert _locate_buttons(app) == []
    assert "尚未读取" in _all_text(app)

    thread_box = next(box for box in app.selectbox if box.label == "当前会话")
    thread_box.select(THREAD).run()
    _click(app, "加载记忆")
    assert "来源报告：业务概览" in _all_text(app)
    app.session_state[workbench_ui.MEMORY_PENDING_RUN_KEY] = {
        "identity": "stale", "thread": THREAD, "run_id": RUN_A,
    }
    _enter_token(app, VIEWER_TOKEN)
    assert not app.exception and not app.error
    assert workbench_ui.MEMORY_PENDING_RUN_KEY not in app.session_state
    assert "来源报告：" not in _all_text(app)
    assert _locate_buttons(app) == []
    assert "尚未读取" in _all_text(app)


def test_075f_path_visible_labels_actual_runs_cleanup_and_read_only(
    rehearsal_harness, monkeypatch,
):
    app, thread_id, first_run, second_run = _prepare_two_runs(
        rehearsal_harness, monkeypatch,
    )
    runs = _runs(rehearsal_harness, thread_id)
    assert [run["run_id"] for run in runs] == [second_run, first_run]
    baseline = _work_snapshot(rehearsal_harness)
    memory_before = _memory_api(rehearsal_harness, thread_id)

    _select(app, "会话记录", first_run)
    assert not app.exception and not app.error
    assert _selected_record(app) == first_run
    _click(app, "加载记忆")
    assert not app.exception and not app.error

    working_other = (
        "来源报告：销售汇总 · 2026-06-01 · 华东 · "
        "已加载窗口第 1 条 · 其他运行；仅可回查，不代表本轮采纳"
    )
    episodic_current = (
        "来源报告：业务概览 · 2026-06-02 · 华南 · "
        "已加载窗口第 2 条 · 当前选中；仅可回查，不代表本轮采纳"
    )
    working_card = _visible_memory_card(
        app, tier_label="工作记忆", summary=FIRST_QUESTION, label=working_other,
    )
    episodic_card = _visible_memory_card(
        app, tier_label="情景记忆", summary=STOCK_C300_TEXT, label=episodic_current,
    )
    assert FIRST_QUESTION in _block_text(working_card)
    assert STOCK_C300_TEXT in _block_text(episodic_card)
    assert _real_all_text(app).count("仅可回查，不代表本轮采纳") >= 4
    _assert_read_only(rehearsal_harness, baseline, memory_before)

    _click_card_locate(app, working_card)
    assert not app.exception and not app.error
    assert _selected_record(app) == second_run
    assert workbench_ui.MEMORY_PENDING_RUN_KEY not in app.session_state
    working_sections = _section_blocks(app)
    assert len(working_sections) == 1
    working_section_text = _block_text(working_sections[0])
    assert SALES_FIRST_TEXT in working_section_text
    assert STOCK_C300_TEXT not in working_section_text
    assert POLICY_PASSAGE not in working_section_text
    working_selected = (
        "来源报告：销售汇总 · 2026-06-01 · 华东 · "
        "已加载窗口第 1 条 · 当前选中；仅可回查，不代表本轮采纳"
    )
    episodic_other = (
        "来源报告：业务概览 · 2026-06-02 · 华南 · "
        "已加载窗口第 2 条 · 其他运行；仅可回查，不代表本轮采纳"
    )
    working_card = _visible_memory_card(
        app, tier_label="工作记忆", summary=FIRST_QUESTION, label=working_selected,
    )
    episodic_card = _visible_memory_card(
        app, tier_label="情景记忆", summary=STOCK_C300_TEXT, label=episodic_other,
    )
    _assert_read_only(rehearsal_harness, baseline, memory_before)
    assert len(rehearsal_harness.requests("GET", "/agent/memories")) == 1
    assert len(rehearsal_harness.requests("GET", "/agent/memories/context")) == 0

    _click_card_locate(app, episodic_card)
    assert not app.exception and not app.error
    assert _selected_record(app) == first_run
    assert workbench_ui.MEMORY_PENDING_RUN_KEY not in app.session_state
    historical_sections = _section_blocks(app)
    assert len(historical_sections) == 3
    historical_text = "\n".join(
        _block_text(section) for section in historical_sections
    )
    assert SALES_SECOND_TEXT in historical_text
    assert STOCK_C300_TEXT in historical_text
    assert POLICY_PASSAGE in historical_text
    assert SALES_FIRST_TEXT not in historical_text
    episodic_selected = (
        "来源报告：业务概览 · 2026-06-02 · 华南 · "
        "已加载窗口第 2 条 · 当前选中；仅可回查，不代表本轮采纳"
    )
    _visible_memory_card(
        app, tier_label="工作记忆", summary=FIRST_QUESTION, label=working_other,
    )
    _visible_memory_card(
        app, tier_label="情景记忆", summary=STOCK_C300_TEXT, label=episodic_selected,
    )
    _assert_read_only(rehearsal_harness, baseline, memory_before)
    assert len(rehearsal_harness.requests("GET", "/agent/memories")) == 1

    _select(app, "会话记录", second_run)
    assert not app.exception and not app.error
    assert _selected_record(app) == second_run
    returned_sections = _section_blocks(app)
    assert len(returned_sections) == 1
    returned_text = _block_text(returned_sections[0])
    assert SALES_FIRST_TEXT in returned_text
    assert STOCK_C300_TEXT not in returned_text
    assert POLICY_PASSAGE not in returned_text
    assert "▶ 当前定位章节" not in [caption.value for caption in app.caption]
    assert workbench_ui.MEMORY_PENDING_RUN_KEY not in app.session_state
    assert not any(
        isinstance(key, str) and key.startswith(("source-", "section-focus-", "trace-nav-"))
        for key in app.session_state.keys()
    )
    assert "定位来源运行" in _button_labels(app)
    _assert_read_only(rehearsal_harness, baseline, memory_before)
    assert len(rehearsal_harness.requests("GET", "/agent/memories")) == 1
    assert len(rehearsal_harness.requests("GET", "/agent/memories/context")) == 0
