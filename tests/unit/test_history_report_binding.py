"""EA-069: history report ownership binding in the workbench."""

from __future__ import annotations

import httpx
import pytest

from enterprise_rag.apps.enterprise_agent import ui as workbench_ui

from test_sales_comparison import _sales_run
from test_workbench_memory import (
    ANALYST_TOKEN,
    ENDPOINT,
    VIEWER_TOKEN,
    FakeWorkbenchAPI,
    _all_text,
    _click,
    _context_item,
    _enter_token,
    _linked_report,
    _memory_item,
    _open_app,
)

THREAD = "thread-a"
RUN_A = "run-a"
RUN_B = "run-b"
RUN_C = "run-c"
UNVERIFIED_MARK = "归属无法核实"
MEMORY_B_ID = "mem-b"
MEMORY_B_CONTENT = "来源指向乙运行"
SINGLE_REPORT = _linked_report(
    "single-task-id-not-a-run", "单报告标题", "单报告正文", "ev-single",
)


class BindingAPI(FakeWorkbenchAPI):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.runs_get_count = 0
        self.runs_mutation_at: int | None = None
        self.runs_mutation = None

    def arm_runs_mutation_on_next_rerun(self, mutation) -> None:
        self.runs_mutation_at = self.runs_get_count + 2
        self.runs_mutation = mutation

    def __call__(self, method, url, **kwargs):
        path = url.removeprefix(ENDPOINT)
        if method == "GET" and path == f"/agent/threads/{THREAD}/runs":
            self.runs_get_count += 1
            if self.runs_mutation_at == self.runs_get_count:
                self.runs_mutation_at = None
                mutation = self.runs_mutation
                self.runs_mutation = None
                mutation()
        return super().__call__(method, url, **kwargs)


def _linked_run(
    run_id: str, title: str, text: str, *, report_task_id: str | None = None,
    evidence_id: str | None = None,
) -> dict:
    return {
        "run_id": run_id,
        "task": {"kind": "overview"},
        "report": _linked_report(
            report_task_id or run_id, title, text, evidence_id or f"ev-{run_id}",
        ),
    }


def _run_box(app):
    return next(box for box in app.selectbox if box.label == "会话记录")


def _locate_buttons(app):
    return [button for button in app.button if button.label == "定位来源运行"]


def _labels(app) -> list[str]:
    return [button.label for button in app.button]


def _assert_no_writes(fake: BindingAPI, before: int = 0) -> None:
    assert not any(
        method in {"PUT", "POST", "DELETE"} for method, _ in fake.requests[before:]
    )


def _open_analyst(monkeypatch, fake: BindingAPI):
    app = _open_app(monkeypatch, fake)
    _enter_token(app, ANALYST_TOKEN)
    assert not app.exception and not app.error
    return app


def _memory_for_run(run_id: str) -> dict:
    return {
        "working": [],
        "episodic": [
            _memory_item(
                "episodic", MEMORY_B_CONTENT, memory_id=MEMORY_B_ID,
                thread_id=THREAD, run_id=run_id,
            ),
        ],
        "semantic": [],
    }


def _mismatch_memory() -> dict:
    return _memory_for_run(RUN_B)


def _memory_context() -> dict:
    return {
        "query": workbench_ui.MEMORY_PREVIEW_QUERY,
        "items": [
            _context_item(
                "episodic", MEMORY_B_ID, MEMORY_B_CONTENT, thread_id=THREAD,
            ),
        ],
    }


def test_ordinary_selection_of_mismatched_report_warns_without_leaking_or_switching(monkeypatch):
    run_a = _linked_run(RUN_A, "甲报告标题", "甲报告正文")
    run_b = _linked_run(RUN_B, "丙报告标题", "丙报告正文", report_task_id=RUN_C)
    fake = BindingAPI(threads_enabled=True, runs={THREAD: [run_a, run_b]})
    app = _open_analyst(monkeypatch, fake)
    assert _run_box(app).value == RUN_A
    assert "甲报告正文" in _all_text(app)

    _run_box(app).select(RUN_B).run()
    assert not app.exception and not app.error
    text = _all_text(app)
    assert UNVERIFIED_MARK in text
    assert "丙报告正文" not in text and "丙报告标题" not in text
    assert f"任务 ID {RUN_C}" not in text
    assert "业务报告" not in text and "工具调用链" not in text
    assert "销售报告只读比较" not in text
    assert "继续任务" not in _labels(app)
    assert "定位对应章节" not in _labels(app)
    assert _run_box(app).value == RUN_B
    assert "甲报告正文" not in text
    _assert_no_writes(fake)

    _run_box(app).select(RUN_A).run()
    assert not app.exception and not app.error
    text = _all_text(app)
    assert "甲报告正文" in text
    assert UNVERIFIED_MARK not in text
    assert _run_box(app).value == RUN_A
    _assert_no_writes(fake)


def test_known_mismatched_run_has_no_memory_locate_and_keeps_manual_warning(monkeypatch):
    run_a = _linked_run(RUN_A, "甲报告标题", "甲报告正文")
    run_b = _linked_run(RUN_B, "丙报告标题", "丙报告正文", report_task_id=RUN_C)
    fake = BindingAPI(
        threads_enabled=True,
        runs={THREAD: [run_a, run_b]},
        memories={ANALYST_TOKEN: _mismatch_memory()},
        contexts={ANALYST_TOKEN: _memory_context()},
    )
    app = _open_analyst(monkeypatch, fake)
    _click(app, "加载记忆")
    assert not app.exception and not app.error
    assert _run_box(app).value == RUN_A
    assert "甲报告正文" in _all_text(app)
    assert len(fake.memory_requests) == 1
    assert not _locate_buttons(app)
    text = _all_text(app)
    assert workbench_ui.MEMORY_LOCATE_BINDING_UNVERIFIED_CAPTION in text
    assert "来源运行无法确认，未提供定位入口。" not in text
    assert "丙报告正文" not in text and "丙报告标题" not in text
    assert f"任务 ID {RUN_C}" not in text
    assert workbench_ui.MEMORY_PENDING_RUN_KEY not in app.session_state

    requests_before = len(fake.requests)
    _click(app, workbench_ui.MEMORY_PREVIEW_BUTTON)
    assert not app.exception and not app.error
    text = _all_text(app)
    assert "第 1 条 · 情景记忆 · 对应已加载列表第 1 条" in text
    assert "本次示例召回第 1 条" in text
    assert workbench_ui.MEMORY_LOCATE_BINDING_UNVERIFIED_CAPTION in text
    assert not _locate_buttons(app)
    assert len(fake.context_requests) == 1
    assert len(fake.memory_requests) == 1
    assert all(method == "GET" for method, _ in fake.requests[requests_before:])
    assert not any(
        path.startswith(("/agent/tasks", "/agent/sources/")) or path.endswith("/resume")
        for _, path in fake.requests[requests_before:]
    )
    _assert_no_writes(fake, requests_before)

    _run_box(app).select(RUN_B).run()
    assert not app.exception and not app.error
    text = _all_text(app)
    assert workbench_ui.REPORT_BINDING_UNVERIFIED_WARNING in text
    assert "丙报告正文" not in text and "丙报告标题" not in text
    assert f"任务 ID {RUN_C}" not in text
    assert "业务报告" not in text and "工具调用链" not in text
    assert "销售报告只读比较" not in text
    assert "继续任务" not in _labels(app)
    assert "定位对应章节" not in _labels(app)
    assert _run_box(app).value == RUN_B
    assert "甲报告正文" not in text
    _assert_no_writes(fake, requests_before)

    _run_box(app).select(RUN_A).run()
    assert not app.exception and not app.error
    text = _all_text(app)
    assert "甲报告正文" in text
    assert "丙报告正文" not in text
    assert _run_box(app).value == RUN_A
    _assert_no_writes(fake, requests_before)


def test_locate_intent_rechecks_binding_before_jump_and_does_not_replay_after_fix(monkeypatch):
    run_a = _linked_run(RUN_A, "甲报告标题", "甲报告正文")
    run_b = _linked_run(RUN_B, "丙报告标题", "丙报告正文")
    fake = BindingAPI(
        threads_enabled=True,
        runs={THREAD: [run_a, run_b]},
        memories={ANALYST_TOKEN: _mismatch_memory()},
    )
    app = _open_analyst(monkeypatch, fake)
    _click(app, "加载记忆")
    assert not app.exception and not app.error
    assert _run_box(app).value == RUN_A
    _click(app, "定位对应章节")
    assert not app.exception and not app.error
    assert "▶ 当前定位章节" in [item.value for item in app.caption]
    focus_keys = {
        key for key in app.session_state
        if isinstance(key, str) and key.startswith("section-focus-")
    }
    assert focus_keys

    requests_before = len(fake.requests)
    gets_before = fake.runs_get_count
    fake.arm_runs_mutation_on_next_rerun(
        lambda: run_b["report"].__setitem__("task_id", RUN_C)
    )

    _click(app, "定位来源运行")
    assert not app.exception and not app.error
    assert fake.runs_get_count == gets_before + 2
    text = _all_text(app)
    assert workbench_ui.MEMORY_LOCATE_UNAVAILABLE_WARNING in text
    assert UNVERIFIED_MARK in text
    assert _run_box(app).value == RUN_A
    assert "甲报告正文" in text
    assert "▶ 当前定位章节" in [item.value for item in app.caption]
    assert focus_keys.issubset(app.session_state.keys())
    assert "丙报告正文" not in text and "丙报告标题" not in text
    assert workbench_ui.MEMORY_PENDING_RUN_KEY not in app.session_state
    assert not _locate_buttons(app)
    assert len(fake.memory_requests) == 1
    assert all(method == "GET" for method, _ in fake.requests[requests_before:])
    assert not any(
        path.startswith(("/agent/tasks", "/agent/sources/")) or path.endswith("/resume")
        for _, path in fake.requests[requests_before:]
    )
    _assert_no_writes(fake, requests_before)

    app.run()
    assert not app.exception and not app.error
    assert _run_box(app).value == RUN_A
    assert "甲报告正文" in _all_text(app)
    assert workbench_ui.MEMORY_PENDING_RUN_KEY not in app.session_state

    run_b["report"]["task_id"] = RUN_B
    app.run()
    assert not app.exception and not app.error
    assert _run_box(app).value == RUN_A
    text = _all_text(app)
    assert "甲报告正文" in text
    assert "丙报告正文" not in text
    assert workbench_ui.MEMORY_LOCATE_UNAVAILABLE_WARNING not in text
    assert UNVERIFIED_MARK not in text
    assert len(_locate_buttons(app)) == 1
    assert len(fake.memory_requests) == 1

    gets_after_fix = fake.runs_get_count
    _click(app, "定位来源运行")
    assert not app.exception and not app.error
    assert fake.runs_get_count == gets_after_fix + 2
    assert _run_box(app).value == RUN_B
    text = _all_text(app)
    assert "丙报告正文" in text
    assert "甲报告正文" not in text
    assert UNVERIFIED_MARK not in text
    assert "▶ 当前定位章节" not in [item.value for item in app.caption]
    assert not any(
        isinstance(key, str) and key.startswith("section-focus-")
        for key in app.session_state
    )
    assert workbench_ui.MEMORY_PENDING_RUN_KEY not in app.session_state
    assert len(fake.memory_requests) == 1
    _assert_no_writes(fake, requests_before)


def test_race_mismatch_with_evicted_original_keeps_055_cleanup(monkeypatch):
    run_a = _linked_run(RUN_A, "甲报告标题", "甲报告正文")
    run_b = _linked_run(RUN_B, "丙报告标题", "丙报告正文")
    fake = BindingAPI(
        threads_enabled=True,
        runs={THREAD: [run_a, run_b]},
        memories={ANALYST_TOKEN: _mismatch_memory()},
    )
    app = _open_analyst(monkeypatch, fake)
    _click(app, "加载记忆")
    assert not app.exception and not app.error
    assert _run_box(app).value == RUN_A
    requests_before = len(fake.requests)

    def mutate():
        run_b["report"]["task_id"] = RUN_C
        fake.runs[THREAD] = [run_b]

    fake.arm_runs_mutation_on_next_rerun(mutate)
    _click(app, "定位来源运行")
    assert not app.exception and not app.error
    text = _all_text(app)
    assert workbench_ui.MEMORY_LOCATE_UNAVAILABLE_WARNING in text
    assert UNVERIFIED_MARK in text
    assert (
        f"原当前记录已移出最近 {workbench_ui.HISTORY_WINDOW_LIMIT} 条加载窗口" in text
    )
    assert _run_box(app).value is None
    assert "丙报告正文" not in text and "甲报告正文" not in text
    assert workbench_ui.MEMORY_PENDING_RUN_KEY not in app.session_state
    assert len(fake.memory_requests) == 1
    assert all(method == "GET" for method, _ in fake.requests[requests_before:])
    _assert_no_writes(fake, requests_before)


def test_pending_report_remains_memory_locatable_without_resume_change(monkeypatch):
    run_a = _linked_run(RUN_A, "甲报告标题", "甲报告正文")
    run_pending = {"run_id": RUN_B, "task": {"kind": "overview"}, "report": None}
    fake = BindingAPI(
        threads_enabled=True,
        runs={THREAD: [run_a, run_pending]},
        memories={ANALYST_TOKEN: _mismatch_memory()},
    )
    app = _open_analyst(monkeypatch, fake)
    _click(app, "加载记忆")
    assert not app.exception and not app.error
    assert _run_box(app).value == RUN_A
    assert len(_locate_buttons(app)) == 1
    requests_before = len(fake.requests)

    _click(app, "定位来源运行")
    assert not app.exception and not app.error
    text = _all_text(app)
    assert _run_box(app).value == RUN_B
    assert "这次任务尚未生成报告" in text
    assert "继续任务" in _labels(app)
    assert UNVERIFIED_MARK not in text
    assert workbench_ui.MEMORY_PENDING_RUN_KEY not in app.session_state
    assert len(fake.memory_requests) == 1
    assert all(method == "GET" for method, _ in fake.requests[requests_before:])
    _assert_no_writes(fake, requests_before)


def test_mismatched_selection_clears_stale_focus_and_comparison_state(monkeypatch):
    run_a = _sales_run(
        RUN_A, day="2026-06-01", region="华东",
        order_count=2, units=12, revenue_cents=145000, evidence_id="ev-a",
    )
    run_b = _sales_run(
        RUN_B, day="2026-06-02", region="华东",
        order_count=3, units=10, revenue_cents=200000, evidence_id="ev-b",
    )
    fake = BindingAPI(
        threads_enabled=True,
        runs={THREAD: [run_a, run_b]},
        memories={ANALYST_TOKEN: _mismatch_memory()},
    )
    app = _open_analyst(monkeypatch, fake)

    comparison_box = next(
        box for box in app.selectbox if box.label == "选择另一条历史记录"
    )
    assert len(comparison_box.options) == 1
    assert "run-b" in comparison_box.options[0]
    comparison_box.select(RUN_B).run()
    assert not app.exception and not app.error
    assert "差额（后日−前日）" in _all_text(app)
    assert any(
        isinstance(key, str) and key.startswith("sales-comparison-")
        for key in app.session_state
    )

    _click(app, "定位对应章节")
    assert not app.exception and not app.error
    assert "▶ 当前定位章节" in [item.value for item in app.caption]
    assert any(
        isinstance(key, str) and key.startswith("section-focus-")
        for key in app.session_state
    )
    assert any(
        isinstance(key, str) and key.startswith("trace-call-")
        for key in app.session_state
    )

    run_b["report"]["task_id"] = RUN_C
    _run_box(app).select(RUN_B).run()
    assert not app.exception and not app.error
    text = _all_text(app)
    assert workbench_ui.REPORT_BINDING_UNVERIFIED_WARNING in text
    assert UNVERIFIED_MARK in text
    assert "差额（后日−前日）" not in text
    assert "销售报告只读比较" not in text
    assert "▶ 当前定位章节" not in [item.value for item in app.caption]
    state_keys = list(app.session_state)
    for prefix in ("section-focus-", "trace-call-", "source-", "sales-comparison-"):
        assert not any(
            isinstance(key, str) and key.startswith(prefix) for key in state_keys
        ), prefix
    assert _run_box(app).value == RUN_B

    run_b["report"]["task_id"] = RUN_B
    app.run()
    assert not app.exception and not app.error
    text = _all_text(app)
    assert UNVERIFIED_MARK not in text
    assert "销售报告只读比较" in text
    assert "差额（后日−前日）" not in text
    assert "▶ 当前定位章节" not in [item.value for item in app.caption]
    comparison_box = next(
        box for box in app.selectbox if box.label == "选择另一条历史记录"
    )
    options = comparison_box.options
    assert len(options) == 1
    assert "run-a" in options[0]
    comparison_box.select(RUN_A).run()
    assert not app.exception and not app.error
    assert "差额（后日−前日）" in _all_text(app)
    _assert_no_writes(fake)


def test_valid_comparison_excludes_mismatched_run_and_mismatched_current_hides_comparison(monkeypatch):
    run_a = _sales_run(
        RUN_A, day="2026-06-01", region="华东",
        order_count=2, units=12, revenue_cents=145000, evidence_id="ev-a",
    )
    run_b = _sales_run(
        RUN_B, day="2026-06-02", region="华东",
        order_count=3, units=10, revenue_cents=200000, evidence_id="ev-b",
    )
    run_c = _sales_run(
        RUN_C, day="2026-06-02", region="华南",
        order_count=1, units=2, revenue_cents=50000, evidence_id="ev-c",
    )
    run_c["report"]["task_id"] = "run-other"
    fake = BindingAPI(threads_enabled=True, runs={THREAD: [run_a, run_b, run_c]})
    app = _open_analyst(monkeypatch, fake)

    comparison_box = next(
        box for box in app.selectbox if box.label == "选择另一条历史记录"
    )
    assert len(comparison_box.options) == 1
    assert "run-b" in comparison_box.options[0]
    assert "run-c" not in comparison_box.options[0]
    comparison_box.select(RUN_B).run()
    assert not app.exception and not app.error
    text = _all_text(app)
    assert "差额（后日−前日）" in text
    assert "华南" not in text

    _run_box(app).select(RUN_C).run()
    assert not app.exception and not app.error
    text = _all_text(app)
    assert UNVERIFIED_MARK in text
    assert "业务报告" not in text and "工具调用链" not in text
    assert "销售报告只读比较" not in text
    assert "华南" not in text
    assert _run_box(app).value == RUN_C
    _assert_no_writes(fake)


def test_pending_report_still_offers_resume_and_mismatched_report_does_not(monkeypatch):
    run_a = _linked_run(RUN_A, "甲报告标题", "甲报告正文")
    run_pending = {"run_id": RUN_B, "task": {"kind": "overview"}, "report": None}
    fake = BindingAPI(threads_enabled=True, runs={THREAD: [run_a, run_pending]})
    app = _open_analyst(monkeypatch, fake)

    _run_box(app).select(RUN_B).run()
    assert not app.exception and not app.error
    text = _all_text(app)
    assert "这次任务尚未生成报告" in text
    assert UNVERIFIED_MARK not in text
    assert "继续任务" in _labels(app)

    _click(app, "继续任务")
    assert not app.exception and not app.error
    assert fake.requests.count(
        ("POST", f"/agent/threads/{THREAD}/runs/{RUN_B}/resume")
    ) == 1


def test_pending_submit_strict_task_id_check_is_retained():
    row = _linked_run(RUN_B, "丙报告标题", "丙报告正文", report_task_id=RUN_C)
    assert workbench_ui._valid_run_rows([row]) == [row]
    assert workbench_ui._valid_run_rows([row], expected_run_id=RUN_B) is None


def test_non_threaded_single_report_with_independent_task_id_still_renders(monkeypatch):
    fake = BindingAPI(threads_enabled=False, next_report=SINGLE_REPORT)
    app = _open_app(monkeypatch, fake)
    _enter_token(app, ANALYST_TOKEN)
    assert not app.exception and not app.error
    _click(app, "生成报告")
    assert not app.exception and not app.error
    text = _all_text(app)
    assert "单报告正文" in text
    assert UNVERIFIED_MARK not in text
    assert fake.requests.count(("POST", "/agent/tasks")) == 1
