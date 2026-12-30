"""EA-068: memory source locate across history window changes."""

from __future__ import annotations

from hashlib import sha256

import httpx
import pytest

from enterprise_rag.apps.enterprise_agent import ui as workbench_ui

from test_workbench_memory import (
    ANALYST_TOKEN,
    ENDPOINT,
    VIEWER_TOKEN,
    FakeWorkbenchAPI,
    _all_text,
    _click,
    _enter_token,
    _linked_report,
    _memory_item,
    _open_app,
)

LOCATE_UNAVAILABLE_WARNING = (
    "来源当前无法定位；未自动切换到其他记录，不推断记录已删除，"
    "也不会自动重试或补取。"
)
CURRENT_EVICTED_WARNING = (
    "原当前记录已移出最近 25 条加载窗口；已清除旧证据定位和比较状态，"
    "未自动切换到其他记录，请从会话记录中明确重新选择。移出窗口不代表记录已删除。"
)
THREAD = "thread-a"
RUN_A = "run-a"
RUN_B = "run-b"


class LocateWindowAPI(FakeWorkbenchAPI):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.runs_get_count = 0
        self.runs_mutation_at: int | None = None
        self.runs_mutation = None
        self.runs_error_at: int | None = None

    def arm_runs_mutation_on_next_rerun(self, mutation) -> None:
        self.runs_mutation_at = self.runs_get_count + 1
        self.runs_mutation = mutation

    def arm_runs_error_on_next_rerun(self) -> None:
        self.runs_error_at = self.runs_get_count + 1

    def __call__(self, method, url, **kwargs):
        path = url.removeprefix(ENDPOINT)
        if method == "GET" and path == f"/agent/threads/{THREAD}/runs":
            self.runs_get_count += 1
            if self.runs_error_at == self.runs_get_count:
                self.runs_error_at = None
                self.requests.append((method, path))
                return httpx.Response(500, json={})
            if self.runs_mutation_at == self.runs_get_count:
                self.runs_mutation_at = None
                mutation = self.runs_mutation
                self.runs_mutation = None
                mutation()
        return super().__call__(method, url, **kwargs)


def _run(run_id: str, title: str, text: str) -> dict:
    return {
        "run_id": run_id,
        "task": {"kind": "overview"},
        "report": _linked_report(run_id, title, text, f"ev-{run_id}"),
    }


def _setup(monkeypatch, *, runs: list[dict] | None = None,
           memories: dict | None = None) -> tuple[LocateWindowAPI, object]:
    records = runs if runs is not None else [
        _run(RUN_A, "甲报告标题", "甲报告正文"),
        _run(RUN_B, "乙报告标题", "乙报告正文"),
    ]
    payload = memories if memories is not None else {
        "working": [],
        "episodic": [
            _memory_item(
                "episodic", "来源指向乙运行", thread_id=THREAD, run_id=RUN_B,
            ),
        ],
        "semantic": [],
    }
    fake = LocateWindowAPI(
        threads_enabled=True,
        runs={THREAD: records},
        memories={ANALYST_TOKEN: payload},
    )
    app = _open_app(monkeypatch, fake)
    _enter_token(app, ANALYST_TOKEN)
    assert not app.exception and not app.error
    assert _current_run_box(app).value == RUN_A
    _click(app, "加载记忆")
    assert not app.exception and not app.error
    return fake, app


def _current_run_box(app):
    return next(box for box in app.selectbox if box.label == "会话记录")


def _locate_buttons(app):
    return [button for button in app.button if button.label == "定位来源运行"]


def _click_locate(app) -> None:
    buttons = _locate_buttons(app)
    assert len(buttons) == 1
    buttons[0].click().run()


def _assert_no_extra_requests(fake: LocateWindowAPI, before: int) -> None:
    new_requests = fake.requests[before:]
    assert all(method == "GET" for method, _ in new_requests)
    assert not any(
        path.startswith(("/agent/tasks", "/agent/sources/"))
        or path.endswith("/resume")
        for _, path in new_requests
    )


def test_target_evicted_while_original_selection_remains_warns_and_keeps_original(
    monkeypatch,
):
    fake, app = _setup(monkeypatch)
    assert fake.memory_requests and len(fake.memory_requests) == 1
    base_runs_gets = fake.runs_get_count
    fake.arm_runs_mutation_on_next_rerun(
        lambda: fake.runs.__setitem__(THREAD, [
            run for run in fake.runs[THREAD] if run["run_id"] != RUN_B
        ])
    )
    requests_before = len(fake.requests)

    _click_locate(app)

    assert not app.exception and not app.error
    assert fake.runs_get_count == base_runs_gets + 1
    assert _current_run_box(app).value == RUN_A
    rendered = _all_text(app)
    assert LOCATE_UNAVAILABLE_WARNING in rendered
    assert "甲报告正文" in rendered
    assert "乙报告正文" not in rendered
    assert workbench_ui.MEMORY_PENDING_RUN_KEY not in app.session_state
    assert len(fake.memory_requests) == 1
    _assert_no_extra_requests(fake, requests_before)

    fake.runs[THREAD] = [
        _run(RUN_A, "甲报告标题", "甲报告正文"),
        _run(RUN_B, "乙报告标题", "乙报告正文"),
    ]
    app.run()
    assert not app.exception and not app.error
    assert _current_run_box(app).value == RUN_A
    assert "乙报告正文" not in _all_text(app)
    assert workbench_ui.MEMORY_PENDING_RUN_KEY not in app.session_state
    assert len(fake.memory_requests) == 1


def test_empty_window_then_target_reappears_does_not_auto_jump(monkeypatch):
    fake, app = _setup(monkeypatch)
    fake.arm_runs_mutation_on_next_rerun(
        lambda: fake.runs.__setitem__(THREAD, [])
    )
    requests_before = len(fake.requests)

    _click_locate(app)

    assert not app.exception and not app.error
    rendered = _all_text(app)
    assert LOCATE_UNAVAILABLE_WARNING in rendered
    assert "会话记录" not in [box.label for box in app.selectbox]
    assert workbench_ui.MEMORY_PENDING_RUN_KEY not in app.session_state
    assert len(fake.memory_requests) == 1
    _assert_no_extra_requests(fake, requests_before)

    fake.runs[THREAD] = [_run(RUN_B, "乙报告标题", "乙报告正文")]
    app.run()
    assert not app.exception and not app.error
    assert _current_run_box(app).value is None
    assert "乙报告正文" not in _all_text(app)
    assert workbench_ui.MEMORY_PENDING_RUN_KEY not in app.session_state
    assert len(fake.memory_requests) == 1


def test_normal_locate_selects_target_once_and_clears_evidence(monkeypatch):
    fake, app = _setup(monkeypatch)
    _click(app, "定位对应章节")
    assert not app.exception and not app.error
    before_trace_keys = {
        key for key in app.session_state
        if isinstance(key, str) and key.startswith("trace-call-")
    }
    assert any(
        isinstance(key, str) and key.startswith("section-focus-")
        for key in app.session_state
    )
    assert before_trace_keys
    requests_before = len(fake.requests)
    base_runs_gets = fake.runs_get_count

    _click_locate(app)

    assert not app.exception and not app.error
    assert fake.runs_get_count == base_runs_gets + 1
    assert _current_run_box(app).value == RUN_B
    rendered = _all_text(app)
    assert "乙报告正文" in rendered
    assert "甲报告正文" not in rendered
    assert LOCATE_UNAVAILABLE_WARNING not in rendered
    assert before_trace_keys.isdisjoint(app.session_state.keys())
    assert not any(
        isinstance(key, str) and key.startswith("section-focus-")
        for key in app.session_state
    )
    assert workbench_ui.MEMORY_PENDING_RUN_KEY not in app.session_state
    assert len(fake.memory_requests) == 1
    _assert_no_extra_requests(fake, requests_before)

    app.run()
    assert not app.exception and not app.error
    assert _current_run_box(app).value == RUN_B
    assert "乙报告正文" in _all_text(app)
    assert len(fake.memory_requests) == 1


def test_malformed_or_mismatched_pending_intent_never_jumps(monkeypatch):
    fake, app = _setup(monkeypatch)
    identity = sha256(ANALYST_TOKEN.encode()).hexdigest()
    cases = [
        ({"identity": "other-identity", "thread": THREAD, "run_id": RUN_B}, False),
        ({"identity": identity, "thread": "thread-other", "run_id": RUN_B}, False),
        ({"identity": identity, "thread": THREAD, "run_id": "run-missing"}, True),
        ({"identity": identity, "thread": THREAD, "run_id": 123}, True),
        ("not-a-dict", False),
    ]
    for intent, expect_warning in cases:
        app.session_state[workbench_ui.MEMORY_PENDING_RUN_KEY] = intent
        app.run()
        assert not app.exception and not app.error
        assert _current_run_box(app).value == RUN_A
        assert "乙报告正文" not in _all_text(app)
        assert workbench_ui.MEMORY_PENDING_RUN_KEY not in app.session_state
        assert (LOCATE_UNAVAILABLE_WARNING in _all_text(app)) is expect_warning
    assert len(fake.memory_requests) == 1


def test_identity_and_thread_switches_clear_pending_locate(monkeypatch):
    fake, app = _setup(monkeypatch)
    identity = sha256(ANALYST_TOKEN.encode()).hexdigest()
    app.session_state[workbench_ui.MEMORY_PENDING_RUN_KEY] = {
        "identity": identity,
        "thread": THREAD,
        "run_id": RUN_B,
    }
    app.text_input[0].input(VIEWER_TOKEN).run()
    assert not app.exception and not app.error
    assert workbench_ui.MEMORY_PENDING_RUN_KEY not in app.session_state
    assert "乙报告正文" not in _all_text(app)

    app.text_input[0].input(ANALYST_TOKEN).run()
    assert not app.exception and not app.error
    assert workbench_ui.MEMORY_PENDING_RUN_KEY not in app.session_state
    assert _current_run_box(app).value == RUN_A
    assert "乙报告正文" not in _all_text(app)

    fake.runs["thread-b"] = [_run("run-c", "丙报告标题", "丙报告正文")]
    fake.threads["thread-b"] = {
        "thread_id": "thread-b", "created_at": "2026-06-01T09:00:00",
    }
    app.run()
    assert not app.exception and not app.error
    app.session_state[workbench_ui.MEMORY_PENDING_RUN_KEY] = {
        "identity": identity,
        "thread": THREAD,
        "run_id": RUN_B,
    }
    next(box for box in app.selectbox if box.label == "当前会话").select("thread-b").run()
    assert not app.exception and not app.error
    assert workbench_ui.MEMORY_PENDING_RUN_KEY not in app.session_state
    assert "乙报告正文" not in _all_text(app)

    next(box for box in app.selectbox if box.label == "当前会话").select(THREAD).run()
    assert not app.exception and not app.error
    assert _current_run_box(app).value == RUN_A
    assert "乙报告正文" not in _all_text(app)
    assert len(fake.memory_requests) == 1


def test_runs_read_failure_clears_pending_locate(monkeypatch):
    fake, app = _setup(monkeypatch)
    fake.arm_runs_error_on_next_rerun()
    requests_before = len(fake.requests)

    _click_locate(app)

    assert not app.exception
    assert workbench_ui.MEMORY_PENDING_RUN_KEY not in app.session_state
    assert len(fake.memory_requests) == 1
    _assert_no_extra_requests(fake, requests_before)

    app.run()
    assert not app.exception and not app.error
    assert _current_run_box(app).value == RUN_A
    assert "乙报告正文" not in _all_text(app)
    assert len(fake.memory_requests) == 1


def test_original_selection_evicted_with_target_keeps_055_behavior(monkeypatch):
    fake, app = _setup(monkeypatch)
    _click(app, "定位对应调用")
    assert any(
        isinstance(key, str) and key.startswith("trace-call-")
        for key in app.session_state
    )
    fake.arm_runs_mutation_on_next_rerun(
        lambda: fake.runs.__setitem__(THREAD, [
            _run("run-c", "丙报告标题", "丙报告正文"),
        ])
    )

    _click_locate(app)

    assert not app.exception and not app.error
    rendered = _all_text(app)
    assert LOCATE_UNAVAILABLE_WARNING in rendered
    assert CURRENT_EVICTED_WARNING in rendered
    assert _current_run_box(app).value is None
    assert "丙报告正文" not in rendered
    assert "乙报告正文" not in rendered
    assert not any(
        isinstance(key, str) and key.startswith(
            ("source-", "trace-call-", "section-focus-", "sales-comparison-"),
        )
        for key in app.session_state
    )
    assert workbench_ui.MEMORY_PENDING_RUN_KEY not in app.session_state
    assert len(fake.memory_requests) == 1


def test_malformed_runs_response_clears_pending_locate_and_restores_selection(
    monkeypatch,
):
    fake, app = _setup(monkeypatch)
    fake.arm_runs_mutation_on_next_rerun(
        lambda: fake.runs.__setitem__(THREAD, [{"run_id": RUN_B}])
    )

    _click_locate(app)

    assert not app.exception
    assert app.error
    assert workbench_ui.MEMORY_PENDING_RUN_KEY not in app.session_state
    assert "服务端运行记录格式无法确认" in _all_text(app)

    fake.runs[THREAD] = [
        _run(RUN_B, "乙报告标题", "乙报告正文"),
        _run(RUN_A, "甲报告标题", "甲报告正文"),
    ]
    app.run()
    assert not app.exception and not app.error
    assert _current_run_box(app).value == RUN_A
    assert "甲报告正文" in _all_text(app)
    assert "乙报告正文" not in _all_text(app)
    assert workbench_ui.MEMORY_PENDING_RUN_KEY not in app.session_state


def test_blocked_pending_submit_does_not_retain_locate_intent(monkeypatch):
    fake, app = _setup(monkeypatch)
    identity = sha256(ANALYST_TOKEN.encode()).hexdigest()
    app.session_state[workbench_ui.PENDING_SUBMIT_KEY] = {
        "identity": identity,
        "thread": THREAD,
        "run_id": "run-uncertain",
        "payload": {"kind": "overview", "question": "合成待核对"},
        "phase": "uncertain",
        "error": "合成不确定",
    }
    app.session_state[workbench_ui.MEMORY_PENDING_RUN_KEY] = {
        "identity": identity,
        "thread": THREAD,
        "run_id": RUN_B,
    }

    app.run()

    assert not app.exception and not app.error
    assert workbench_ui.MEMORY_PENDING_RUN_KEY not in app.session_state
    assert "会话记录" not in [box.label for box in app.selectbox]
    assert "乙报告正文" not in _all_text(app)

    app.session_state[workbench_ui.PENDING_SUBMIT_KEY] = None
    app.run()
    assert not app.exception and not app.error
    assert _current_run_box(app).value == RUN_A
    assert "乙报告正文" not in _all_text(app)
    assert workbench_ui.MEMORY_PENDING_RUN_KEY not in app.session_state
    assert len(fake.memory_requests) == 1
