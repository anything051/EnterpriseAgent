"""EA-074: read-only bidirectional navigation between verified retry records."""

from __future__ import annotations

from hashlib import sha256

from fastapi.testclient import TestClient
import httpx
import pytest

from enterprise_rag.apps.enterprise_agent import ui as workbench_ui
from enterprise_rag.apps.enterprise_agent.contracts import inventory_status
from enterprise_rag.apps.enterprise_agent.tools import ToolFailure

from test_comparison_rehearsal import _submit
from test_demo_rehearsal import _work_snapshot
from test_overview_failure_rehearsal import OVERVIEW_QUESTION, OverviewFailureHarness
from test_workbench_api import (
    ANALYST_TOKEN,
    _FakeRedisFactory,
    _all_text,
    _assert_no_leak,
    _click,
    _evidence_hidden,
)
from test_workbench_resume import _arm_interruption, _run_row
from test_workbench_trace import (
    ANALYST_TOKEN as TRACE_ANALYST_TOKEN,
    VIEWER_TOKEN as TRACE_VIEWER_TOKEN,
    FakeWorkbenchAPI,
    _open_app,
    _rendered_text,
    _report,
    _select_call,
)


@pytest.fixture
def harness(monkeypatch):
    pytest.importorskip("langgraph.graph")
    import enterprise_rag.api.main as main_module

    monkeypatch.setattr(main_module, "Redis", _FakeRedisFactory)
    setup = OverviewFailureHarness(monkeypatch)
    app = setup.build_app()
    with TestClient(app, raise_server_exceptions=False) as client:
        setup.client = client
        original = httpx.Client.request
        monkeypatch.setattr(httpx.Client, "request", setup.redirect(original))
        try:
            yield setup
        finally:
            setup.memory_store.close()


def _retry_step(
    tool: str,
    status: str,
    attempt: int | None,
    *,
    execution_key: str | None = None,
    call_id: str | None = None,
    code: str = "ok",
    reused: bool = False,
    evidence_id: str | None = None,
) -> dict:
    step = {
        "tool": tool,
        "status": status,
        "code": code,
        "elapsed_ms": 10.0,
        "attempt": attempt,
        "reused": reused,
    }
    if execution_key is not None:
        step["execution_key"] = execution_key
    if call_id is not None:
        step["call_id"] = call_id
    if evidence_id is not None:
        step["evidence_id"] = evidence_id
    return step


def _assert_no_work_side_effects(harness, baseline: dict) -> None:
    after = _work_snapshot(harness)
    for key in ("puts", "resumes", "planner", "tools", "attempts", "runs"):
        assert after[key] == baseline[key], f"{key} changed: {baseline[key]} -> {after[key]}"
    assert after == baseline


def _fake_mutation_snapshot(fake: FakeWorkbenchAPI) -> dict:
    return {
        "puts": sum(1 for method, _path in fake.requests if method == "PUT"),
        "thread_posts": sum(
            1 for method, path in fake.requests
            if method == "POST" and path == "/agent/threads"
        ),
        "task_posts": sum(
            1 for method, path in fake.requests
            if method == "POST" and path == "/agent/tasks"
        ),
        "resumes": sum(
            1 for method, path in fake.requests
            if method == "POST" and path.endswith("/resume")
        ),
    }


def _selected_call_index(app) -> int:
    return next(box for box in app.selectbox if box.label == "查看单次调用依据").value


def _button_labels(app) -> list[str]:
    return [button.label for button in app.button]


def _retry_nav_keys(app) -> list[str]:
    return [
        key for key in app.session_state
        if isinstance(key, str) and key.startswith("trace-nav-")
    ]


def _flaky_inventory(harness, monkeypatch) -> dict:
    original_execute = harness.tools.execute
    failed_once = {"value": False}

    def flaky_execute(params):
        if isinstance(params, inventory_status) and not failed_once["value"]:
            failed_once["value"] = True
            raise ToolFailure("inventory_timeout")
        return original_execute(params)

    monkeypatch.setattr(harness.tools, "execute", flaky_execute)
    return failed_once


def _prepare_harness_app(harness):
    app = harness.open_app()
    app.text_input[0].input(ANALYST_TOKEN).run()
    _click(app, "载入演示制度")
    _click(app, "新建会话")
    _submit(
        app,
        kind="overview",
        day="2026-06-02",
        region="华南",
        question=OVERVIEW_QUESTION,
        sku="C300",
    )
    return app


def test_apptest_retry_navigation_round_trip_success_reuse_and_focus(harness, monkeypatch):
    interruption = _arm_interruption(monkeypatch, "inventory_status")
    failed_once = _flaky_inventory(harness, monkeypatch)
    app = _prepare_harness_app(harness)

    assert not app.exception
    assert failed_once["value"] is True
    assert interruption == {"armed": False, "fired": 1, "tool": "inventory_status"}
    puts = harness.requests("PUT")
    assert len(puts) == 1 and puts[0]["status"] == 500
    thread_id = puts[0]["path"].split("/")[3]
    run_id = puts[0]["path"].split("/")[5]

    app.run()
    app.run()
    _click(app, "继续任务")
    assert not app.exception
    assert not app.error
    report = _run_row(harness, thread_id, run_id)["report"]
    assert len(report["audit"]) == 4
    baseline = _work_snapshot(harness)
    assert baseline == {
        "puts": 1,
        "thread_posts": 1,
        "resumes": 1,
        "planner": 2,
        "tools": 3,
        "attempts": 4,
        "runs": 1,
    }

    _select_call(app, 1)
    assert not app.exception and not app.error
    _assert_no_work_side_effects(harness, baseline)
    selected = _rendered_text(app)
    assert "**第 2 条调用依据** · 库存快照 · 失败" in selected
    assert "查看重试记录" in _button_labels(app)
    assert "查看首次失败" not in _button_labels(app)
    assert "采纳判定：未采纳（该次调用未成功）" in selected
    assert "对应依据：库存 HTTP API" not in selected
    assert "定位对应章节" not in _button_labels(app)

    _click(app, "查看重试记录")
    assert not app.exception and not app.error
    _assert_no_work_side_effects(harness, baseline)
    assert _selected_call_index(app) == 2
    selected = _rendered_text(app)
    assert "**第 3 条调用依据** · 库存快照 · 成功" in selected
    assert "对应报告章节：第 2 节 · 库存快照" in selected
    assert "对应依据：库存 HTTP API" in selected
    assert "查看首次失败" in _button_labels(app)
    assert "查看重试记录" not in _button_labels(app)
    assert "定位对应章节" in _button_labels(app)
    markdown = [item.value for item in app.markdown]
    assert any(
        line.startswith("**3. 库存快照** · 成功 · 已复用") and line.endswith(" · 重试")
        for line in markdown
    )

    _click(app, "定位对应章节")
    assert not app.exception and not app.error
    _assert_no_work_side_effects(harness, baseline)
    assert "▶ 当前定位章节" in [item.value for item in app.caption]
    assert next(
        expander for expander in app.expander if expander.label == "库存 HTTP API"
    ).proto.expanded is True

    _click(app, "查看首次失败")
    assert not app.exception and not app.error
    _assert_no_work_side_effects(harness, baseline)
    assert _selected_call_index(app) == 1
    assert "▶ 当前定位章节" not in [item.value for item in app.caption]
    assert next(
        expander for expander in app.expander if expander.label == "库存 HTTP API"
    ).proto.expanded is False
    selected = _rendered_text(app)
    assert "**第 2 条调用依据** · 库存快照 · 失败" in selected
    assert "对应报告章节：第 2 节 · 库存快照" not in selected
    assert "对应依据：库存 HTTP API" not in selected
    assert "采纳判定：未采纳（该次调用未成功）" in selected
    assert "查看重试记录" in _button_labels(app)

    _click(app, "查看重试记录")
    assert not app.exception and not app.error
    _assert_no_work_side_effects(harness, baseline)
    assert _selected_call_index(app) == 2
    assert "▶ 当前定位章节" not in [item.value for item in app.caption]
    assert "定位对应章节" in _button_labels(app)
    markdown = [item.value for item in app.markdown]
    assert sum("已复用" in line for line in markdown if line.startswith("**")) == 1

    _assert_no_leak(
        app,
        [ANALYST_TOKEN, thread_id, *_evidence_hidden([{"report": report}])],
    )


def test_apptest_persistent_failure_retry_navigation_has_no_fabricated_evidence(
    harness, monkeypatch,
):
    failed_once = _flaky_inventory(harness, monkeypatch)
    harness.tools.fail_inventory = True
    app = _prepare_harness_app(harness)

    assert not app.exception and not app.error
    assert failed_once["value"] is True
    puts = harness.requests("PUT")
    thread_id = puts[0]["path"].split("/")[3]
    run_id = puts[0]["path"].split("/")[5]
    report = _run_row(harness, thread_id, run_id)["report"]
    inventory_steps = [
        step for step in report["audit"] if step["tool"] == "inventory_status"
    ]
    assert [
        (step["attempt"], step["status"], step["code"])
        for step in inventory_steps
    ] == [
        (1, "failed", "inventory_timeout"),
        (2, "failed", "inventory_unavailable"),
    ]
    baseline = _work_snapshot(harness)

    _select_call(app, 1)
    assert not app.exception and not app.error
    _assert_no_work_side_effects(harness, baseline)
    selected = _rendered_text(app)
    assert "**第 2 条调用依据** · 库存快照 · 失败" in selected
    assert "查看重试记录" in _button_labels(app)
    assert "查看首次失败" not in _button_labels(app)
    assert "定位对应章节" not in _button_labels(app)
    assert "对应依据：库存 HTTP API" not in selected
    assert "采纳判定：未采纳（该次调用未成功）" in selected

    _click(app, "查看重试记录")
    assert not app.exception and not app.error
    _assert_no_work_side_effects(harness, baseline)
    assert _selected_call_index(app) == 2
    selected = _rendered_text(app)
    assert "**第 3 条调用依据** · 库存快照 · 失败" in selected
    assert (
        "重试关联：首次失败审计序号 2（失败 · 库存查询超时）；"
        "本次重试审计序号 3（失败 · 库存服务不可用）"
    ) in selected
    assert "查看首次失败" in _button_labels(app)
    assert "查看重试记录" not in _button_labels(app)
    assert "定位对应章节" not in _button_labels(app)
    assert "对应依据：库存 HTTP API" not in selected
    assert "对应报告章节" not in selected
    assert "采纳判定：未采纳（该次调用未成功）" in selected

    _click(app, "查看首次失败")
    assert not app.exception and not app.error
    _assert_no_work_side_effects(harness, baseline)
    assert _selected_call_index(app) == 1
    selected = _rendered_text(app)
    assert "**第 2 条调用依据** · 库存快照 · 失败" in selected
    assert "查看重试记录" in _button_labels(app)
    assert "查看首次失败" not in _button_labels(app)
    assert "对应依据：库存 HTTP API" not in selected
    assert "采纳判定：未采纳（该次调用未成功）" in selected
    assert "▶ 当前定位章节" not in [item.value for item in app.caption]

    _assert_no_leak(
        app,
        [ANALYST_TOKEN, thread_id, *_evidence_hidden([{"report": report}])],
    )


def test_apptest_missing_ambiguous_or_unpaired_retry_groups_have_no_navigation(monkeypatch):
    hidden = [
        "hidden-missing-call", "hidden-ambig-key", "hidden-ambig-call-a",
        "hidden-ambig-call-b", "hidden-orphan-key", "hidden-orphan-call",
        "hidden-three-key", "hidden-three-call",
    ]
    report = _report(
        task_id="report-retry-navigation-abnormal",
        audit=[
            _retry_step(
                "inventory_status", "failed", 1,
                call_id=hidden[0], code="inventory_timeout",
            ),
            _retry_step(
                "inventory_status", "ok", 2,
                call_id=hidden[0], evidence_id="ev-stock",
            ),
            _retry_step(
                "inventory_status", "failed", 1,
                execution_key=hidden[1], call_id=hidden[2], code="inventory_timeout",
            ),
            _retry_step(
                "inventory_status", "ok", 2,
                execution_key=hidden[1], call_id=hidden[3], evidence_id="ev-stock",
            ),
            _retry_step(
                "inventory_status", "failed", 2,
                execution_key=hidden[4], call_id=hidden[5], code="inventory_unavailable",
            ),
            _retry_step(
                "inventory_status", "failed", 1,
                execution_key=hidden[6], call_id=hidden[7], code="inventory_timeout",
            ),
            _retry_step(
                "inventory_status", "failed", 2,
                execution_key=hidden[6], call_id=hidden[7], code="inventory_unavailable",
            ),
            _retry_step(
                "inventory_status", "ok", 3,
                execution_key=hidden[6], call_id=hidden[7], evidence_id="ev-stock",
            ),
        ],
    )
    fake = FakeWorkbenchAPI(threads_enabled=False, next_report=report)
    app = _open_app(monkeypatch, fake)
    app.text_input[0].input(TRACE_ANALYST_TOKEN).run()
    next(button for button in app.button if button.label == "生成报告").click().run()

    assert not app.exception and not app.error
    baseline = _fake_mutation_snapshot(fake)
    assert "查看重试记录" not in _button_labels(app)
    assert "查看首次失败" not in _button_labels(app)
    for index in range(len(report["audit"])):
        _select_call(app, index)
        assert not app.exception and not app.error
        assert "重试关联：" not in _all_text(app)
        assert "查看重试记录" not in _button_labels(app)
        assert "查看首次失败" not in _button_labels(app)
        assert _fake_mutation_snapshot(fake) == baseline
    rendered = _all_text(app)
    for value in hidden:
        assert value not in rendered


def test_apptest_redraw_relation_change_does_not_misjump(monkeypatch):
    run_a = _report(
        task_id="run-a",
        audit=[
            _retry_step(
                "inventory_status", "failed", 1,
                execution_key="a-key", call_id="a-call", code="inventory_timeout",
            ),
            _retry_step(
                "inventory_status", "ok", 2,
                execution_key="a-key", call_id="a-call", evidence_id="ev-stock",
                reused=True,
            ),
        ],
    )
    fake = FakeWorkbenchAPI(
        threads_enabled=True,
        runs={
            "thread-demo": [
                {"run_id": "run-a", "task": {"kind": "overview"}, "report": run_a},
            ],
        },
    )
    app = _open_app(monkeypatch, fake)
    app.text_input[0].input(TRACE_ANALYST_TOKEN).run()
    assert not app.exception and not app.error
    baseline = _fake_mutation_snapshot(fake)

    _select_call(app, 0)
    assert "查看重试记录" in _button_labels(app)
    fake.runs["thread-demo"][0]["report"]["audit"] = [
        _retry_step(
            "sales_summary", "ok", 1,
            execution_key="other-key", call_id="other-call", evidence_id="ev-sales",
        ),
        _retry_step(
            "inventory_status", "failed", 1,
            execution_key="new-key", call_id="new-call", code="inventory_timeout",
        ),
        _retry_step(
            "inventory_status", "ok", 2,
            execution_key="new-key", call_id="new-call", evidence_id="ev-stock",
        ),
    ]

    _click(app, "查看重试记录")
    assert not app.exception and not app.error
    assert _selected_call_index(app) == 0
    selected = _rendered_text(app)
    assert "**第 1 条调用依据** · 销售汇总 · 成功" in selected
    assert "**第 2 条调用依据**" not in selected
    assert not _retry_nav_keys(app)
    assert _fake_mutation_snapshot(fake) == baseline

    _select_call(app, 1)
    assert "查看重试记录" in _button_labels(app)
    fake.runs["thread-demo"][0]["report"]["audit"][1]["execution_key"] = "changed-key"
    fake.runs["thread-demo"][0]["report"]["audit"][2]["execution_key"] = "changed-key"
    _click(app, "查看重试记录")
    assert not app.exception and not app.error
    assert _selected_call_index(app) == 1
    assert "**第 2 条调用依据** · 库存快照 · 失败" in _rendered_text(app)
    assert not _retry_nav_keys(app)
    assert _fake_mutation_snapshot(fake) == baseline

    _click(app, "查看重试记录")
    assert not app.exception and not app.error
    assert _selected_call_index(app) == 2
    assert "**第 3 条调用依据** · 库存快照 · 成功" in _rendered_text(app)
    assert not _retry_nav_keys(app)
    assert _fake_mutation_snapshot(fake) == baseline


def test_apptest_stale_intent_preserves_manual_selection_and_reuse_marker(monkeypatch):
    report = _report(
        task_id="report-retry-navigation-manual",
        audit=[
            _retry_step(
                "inventory_status", "failed", 1,
                execution_key="manual-key", call_id="manual-call", code="inventory_timeout",
            ),
            _retry_step(
                "inventory_status", "ok", 2,
                execution_key="manual-key", call_id="manual-call",
                evidence_id="ev-stock", reused=True,
            ),
            _retry_step(
                "sales_summary", "ok", 1,
                execution_key="other-key", call_id="other-call", evidence_id="ev-sales",
            ),
        ],
    )
    fake = FakeWorkbenchAPI(threads_enabled=False, next_report=report)
    app = _open_app(monkeypatch, fake)
    app.text_input[0].input(TRACE_ANALYST_TOKEN).run()
    next(button for button in app.button if button.label == "生成报告").click().run()
    assert not app.exception and not app.error
    baseline = _fake_mutation_snapshot(fake)

    _select_call(app, 2)
    assert _selected_call_index(app) == 2
    assert "**第 3 条调用依据** · 销售汇总 · 成功" in _rendered_text(app)
    markdown = [item.value for item in app.markdown]
    assert any(
        line.startswith("**2. 库存快照** · 成功 · 已复用") and line.endswith(" · 重试")
        for line in markdown
    )

    key_hash = sha256(f"single|{report['task_id']}".encode()).hexdigest()[:16]
    app.session_state[f"trace-nav-{key_hash}"] = {
        "scope": "single",
        "report_id": report["task_id"],
        "source_order": 1,
        "target_order": 2,
        "source_role": "首次失败",
        "target_role": "重试",
        "pair_fingerprint": workbench_ui._retry_pair_fingerprint(report["audit"], 1, 2),
    }
    app.run()
    assert not app.exception and not app.error
    assert _selected_call_index(app) == 2
    assert "**第 3 条调用依据** · 销售汇总 · 成功" in _rendered_text(app)
    assert not _retry_nav_keys(app)
    assert _fake_mutation_snapshot(fake) == baseline
    markdown = [item.value for item in app.markdown]
    assert any(
        line.startswith("**2. 库存快照** · 成功 · 已复用") and line.endswith(" · 重试")
        for line in markdown
    )


def test_apptest_retry_navigation_isolated_across_reports_threads_and_identity(monkeypatch):
    run_a = _report(
        task_id="run-a",
        audit=[
            _retry_step(
                "inventory_status", "failed", 1,
                execution_key="a-first-key", call_id="a-first-call",
                code="inventory_timeout",
            ),
            _retry_step(
                "inventory_status", "ok", 2,
                execution_key="a-first-key", call_id="a-first-call",
                evidence_id="ev-stock",
            ),
        ],
    )
    run_b = _report(
        task_id="run-b",
        audit=[
            _retry_step(
                "sales_summary", "ok", 1,
                execution_key="b-sales-key", call_id="b-sales-call",
                evidence_id="ev-sales",
            ),
            _retry_step(
                "inventory_status", "failed", 1,
                execution_key="b-first-key", call_id="b-first-call",
                code="inventory_timeout",
            ),
            _retry_step(
                "inventory_status", "ok", 2,
                execution_key="b-first-key", call_id="b-first-call",
                evidence_id="ev-stock",
            ),
        ],
    )
    run_c = _report(
        task_id="run-c",
        audit=[
            _retry_step(
                "inventory_status", "failed", 1,
                execution_key="c-first-key", call_id="c-first-call",
                code="inventory_timeout",
            ),
            _retry_step(
                "inventory_status", "ok", 2,
                execution_key="c-first-key", call_id="c-first-call",
                evidence_id="ev-stock",
            ),
        ],
    )
    fake = FakeWorkbenchAPI(
        threads_enabled=True,
        runs={
            "thread-demo": [
                {"run_id": "run-a", "task": {"kind": "overview"}, "report": run_a},
                {"run_id": "run-b", "task": {"kind": "overview"}, "report": run_b},
            ],
            "thread-two": [
                {"run_id": "run-c", "task": {"kind": "overview"}, "report": run_c},
            ],
        },
    )
    app = _open_app(monkeypatch, fake)
    app.text_input[0].input(TRACE_ANALYST_TOKEN).run()
    assert not app.exception and not app.error
    baseline = _fake_mutation_snapshot(fake)

    _select_call(app, 0)
    assert "查看重试记录" in _button_labels(app)
    next(box for box in app.selectbox if box.label == "会话记录").select("run-b").run()
    assert not app.exception and not app.error
    assert not _retry_nav_keys(app)
    assert _selected_call_index(app) == 0
    assert "**第 1 条调用依据** · 销售汇总 · 成功" in _rendered_text(app)
    assert "**第 2 条调用依据**" not in _rendered_text(app)
    assert _fake_mutation_snapshot(fake) == baseline

    _select_call(app, 1)
    assert "查看重试记录" in _button_labels(app)
    key_a = sha256("thread-demo:run-a|run-a".encode()).hexdigest()[:16]
    app.session_state[f"trace-nav-{key_a}"] = {
        "scope": "thread-demo:run-a",
        "report_id": "run-a",
        "source_order": 1,
        "target_order": 2,
        "source_role": "首次失败",
        "target_role": "重试",
        "pair_fingerprint": workbench_ui._retry_pair_fingerprint(run_a["audit"], 1, 2),
    }
    app.run()
    assert not app.exception and not app.error
    assert _selected_call_index(app) == 1
    assert "**第 2 条调用依据** · 库存快照 · 失败" in _rendered_text(app)
    assert not _retry_nav_keys(app)
    assert _fake_mutation_snapshot(fake) == baseline

    key_b = sha256("thread-demo:run-b|run-b".encode()).hexdigest()[:16]
    app.session_state[f"trace-nav-{key_b}"] = {
        "scope": "thread-demo:run-b",
        "report_id": "run-b",
        "source_order": 2,
        "target_order": 3,
        "source_role": "首次失败",
        "target_role": "重试",
        "pair_fingerprint": workbench_ui._retry_pair_fingerprint(run_b["audit"], 2, 3),
    }
    next(box for box in app.selectbox if box.label == "当前会话").select("thread-two").run()
    assert not app.exception and not app.error
    assert not _retry_nav_keys(app)
    assert _selected_call_index(app) == 0
    assert "**第 1 条调用依据** · 库存快照 · 失败" in _rendered_text(app)
    assert _fake_mutation_snapshot(fake) == baseline

    key_c = sha256("thread-two:run-c|run-c".encode()).hexdigest()[:16]
    app.session_state[f"trace-nav-{key_c}"] = {
        "scope": "thread-two:run-c",
        "report_id": "run-c",
        "source_order": 1,
        "target_order": 2,
        "source_role": "首次失败",
        "target_role": "重试",
        "pair_fingerprint": workbench_ui._retry_pair_fingerprint(run_c["audit"], 1, 2),
    }
    app.text_input[0].input(TRACE_VIEWER_TOKEN).run()
    assert not app.exception and not app.error
    assert not _retry_nav_keys(app)
    assert _fake_mutation_snapshot(fake) == baseline

    rendered = _all_text(app)
    for hidden in (
        "a-first-key", "a-first-call", "b-sales-key", "b-sales-call",
        "b-first-key", "b-first-call", "c-first-key", "c-first-call",
    ):
        assert hidden not in rendered


class _EarlyExitRunsAPI(FakeWorkbenchAPI):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.runs_failure: str | None = None

    def __call__(self, method: str, url: str, **kwargs):
        if method == "GET" and url.endswith("/runs"):
            if self.runs_failure == "read_error":
                return httpx.Response(503, json={})
            if self.runs_failure == "malformed":
                return httpx.Response(200, json={"runs": "invalid"})
        return super().__call__(method, url, **kwargs)


def _retry_pair_report(task_id: str) -> dict:
    return _report(
        task_id=task_id,
        audit=[
            _retry_step(
                "inventory_status", "failed", 1,
                execution_key="pair-key", call_id="pair-call",
                code="inventory_timeout",
            ),
            _retry_step(
                "inventory_status", "ok", 2,
                execution_key="pair-key", call_id="pair-call",
                evidence_id="ev-stock",
            ),
        ],
    )


def _retry_pair_run(run_id: str, report: dict) -> dict:
    return {"run_id": run_id, "task": {"kind": "overview"}, "report": report}


@pytest.mark.parametrize(
    ("early_exit", "expected_message"),
    [
        ("empty_history", "提交任务后查看报告、引用与工具调用记录。"),
        ("read_error", "请求失败（HTTP 503）。"),
        ("malformed", "服务端运行记录格式无法确认"),
        ("report_none", "这次任务尚未生成报告"),
        ("submit_blocked", "本次提交核对"),
    ],
)
def test_apptest_retry_navigation_discarded_when_target_report_not_rendered(
    monkeypatch, early_exit, expected_message,
):
    run_id = "run-retry-pair"
    report = _retry_pair_report(run_id)
    fake = _EarlyExitRunsAPI(
        threads_enabled=True,
        runs={"thread-demo": [_retry_pair_run(run_id, report)]},
    )
    app = _open_app(monkeypatch, fake)
    app.text_input[0].input(TRACE_ANALYST_TOKEN).run()
    assert not app.exception and not app.error
    baseline = _fake_mutation_snapshot(fake)

    _select_call(app, 0)
    assert "查看重试记录" in _button_labels(app)
    assert "**第 1 条调用依据** · 库存快照 · 失败" in _rendered_text(app)
    app.session_state["unrelated-state"] = "keep"

    if early_exit == "empty_history":
        fake.runs["thread-demo"] = []
    elif early_exit == "read_error":
        fake.runs_failure = "read_error"
    elif early_exit == "malformed":
        fake.runs_failure = "malformed"
    elif early_exit == "report_none":
        fake.runs["thread-demo"][0]["report"] = None
    elif early_exit == "submit_blocked":
        app.session_state[workbench_ui.PENDING_SUBMIT_KEY] = {
            "identity": sha256(TRACE_ANALYST_TOKEN.encode()).hexdigest(),
            "thread": "thread-demo",
            "run_id": "run-missing",
            "payload": {"kind": "overview"},
            "phase": "uncertain",
            "error": "连接中断",
        }

    _click(app, "查看重试记录")
    assert not app.exception
    assert expected_message in _rendered_text(app)
    assert not _retry_nav_keys(app)
    assert app.session_state["unrelated-state"] == "keep"
    assert _fake_mutation_snapshot(fake) == baseline

    fake.runs["thread-demo"] = [_retry_pair_run(run_id, report)]
    fake.runs_failure = None
    if workbench_ui.PENDING_SUBMIT_KEY in app.session_state:
        del app.session_state[workbench_ui.PENDING_SUBMIT_KEY]
    app.run()
    assert not app.exception and not app.error
    assert _selected_call_index(app) == 0
    assert "**第 1 条调用依据** · 库存快照 · 失败" in _rendered_text(app)
    assert not _retry_nav_keys(app)
    assert app.session_state["unrelated-state"] == "keep"
    assert _fake_mutation_snapshot(fake) == baseline

    _click(app, "查看重试记录")
    assert not app.exception and not app.error
    assert _selected_call_index(app) == 1
    assert "**第 2 条调用依据** · 库存快照 · 成功" in _rendered_text(app)
    assert not _retry_nav_keys(app)
    assert app.session_state["unrelated-state"] == "keep"
    assert _fake_mutation_snapshot(fake) == baseline


def test_apptest_stale_intent_without_selection_key_does_not_jump(monkeypatch):
    run_id = "run-retry-pair"
    report = _retry_pair_report(run_id)
    fake = FakeWorkbenchAPI(
        threads_enabled=True,
        runs={"thread-demo": [_retry_pair_run(run_id, None)]},
    )
    app = _open_app(monkeypatch, fake)
    app.text_input[0].input(TRACE_ANALYST_TOKEN).run()
    assert not app.exception and not app.error
    assert "这次任务尚未生成报告" in _rendered_text(app)
    baseline = _fake_mutation_snapshot(fake)

    key_hash = sha256(f"thread-demo:{run_id}|{run_id}".encode()).hexdigest()[:16]
    assert f"trace-call-{key_hash}" not in app.session_state
    app.session_state[f"trace-nav-{key_hash}"] = {
        "scope": f"thread-demo:{run_id}",
        "report_id": run_id,
        "source_order": 1,
        "target_order": 2,
        "source_role": "首次失败",
        "target_role": "重试",
        "pair_fingerprint": workbench_ui._retry_pair_fingerprint(report["audit"], 1, 2),
    }
    fake.runs["thread-demo"][0]["report"] = report
    app.run()
    assert not app.exception and not app.error
    assert _selected_call_index(app) == 0
    assert "**第 1 条调用依据** · 库存快照 · 失败" in _rendered_text(app)
    assert not _retry_nav_keys(app)
    assert _fake_mutation_snapshot(fake) == baseline

    _click(app, "查看重试记录")
    assert not app.exception and not app.error
    assert _selected_call_index(app) == 1
    assert "**第 2 条调用依据** · 库存快照 · 成功" in _rendered_text(app)
    assert not _retry_nav_keys(app)
    assert _fake_mutation_snapshot(fake) == baseline
