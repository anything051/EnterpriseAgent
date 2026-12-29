"""EA-073: strict retry links and redaction in the workbench tool trace."""

from __future__ import annotations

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


def test_retry_links_require_exact_identity_and_contiguous_failure_start():
    audit = [
        _retry_step("inventory_status", "failed", 1, execution_key="valid-key", call_id="valid-call", code="inventory_timeout"),
        _retry_step("inventory_status", "ok", 2, execution_key="valid-key", call_id="valid-call", evidence_id="ev-stock"),
        _retry_step("inventory_status", "failed", 1, execution_key="same-key-call", call_id="call-one", code="inventory_timeout"),
        _retry_step("inventory_status", "ok", 2, execution_key="same-key-call", call_id="call-two"),
        _retry_step("inventory_status", "failed", 1, execution_key="key-one", call_id="shared-call", code="inventory_timeout"),
        _retry_step("inventory_status", "ok", 2, execution_key="key-two", call_id="shared-call"),
        _retry_step("sales_summary", "failed", 1, execution_key="tool-key", call_id="tool-call", code="sql_timeout"),
        _retry_step("inventory_status", "ok", 2, execution_key="tool-key", call_id="tool-call"),
        _retry_step("inventory_status", "failed", 1, execution_key="gap-key", call_id="gap-call", code="inventory_timeout"),
        _retry_step("inventory_status", "ok", 3, execution_key="gap-key", call_id="gap-call"),
        _retry_step("inventory_status", "rejected", 1, execution_key="reject-key", call_id="reject-call", code="invalid_arguments"),
        _retry_step("inventory_status", "ok", 2, execution_key="reject-key", call_id="reject-call"),
        _retry_step("inventory_status", "failed", 1, execution_key="", call_id="blank-key-call", code="inventory_timeout"),
        _retry_step("inventory_status", "ok", 2, execution_key="", call_id="blank-key-call"),
        _retry_step("inventory_status", "failed", 1, execution_key="dup-key", call_id="dup-call", code="inventory_timeout"),
        _retry_step("inventory_status", "ok", 1, execution_key="dup-key", call_id="dup-call"),
        _retry_step("inventory_status", "ok", 1, execution_key="ok-key", call_id="ok-call"),
        _retry_step("inventory_status", "ok", 2, execution_key="ok-key", call_id="ok-call"),
        _retry_step("inventory_status", "failed", 2, execution_key="late-key", call_id="late-call", code="inventory_timeout"),
        _retry_step("inventory_status", "ok", 3, execution_key="late-key", call_id="late-call"),
        _retry_step("inventory_status", "failed", 1, execution_key="reuse-key", call_id="reuse-call", code="inventory_timeout"),
        _retry_step("inventory_status", "ok", 2, execution_key="reuse-key", call_id="reuse-call", reused=True),
        _retry_step("inventory_status", "failed", 1, execution_key="break-key", call_id="break-call", code="inventory_timeout"),
        _retry_step("inventory_status", "ok", 2, execution_key="break-key", call_id="break-call"),
        _retry_step("inventory_status", "ok", 3, execution_key="break-key", call_id="break-call"),
        _retry_step("inventory_status", "failed", 1, execution_key="no-call-key", code="inventory_timeout"),
        _retry_step("inventory_status", "ok", 2, execution_key="no-call-key"),
        _retry_step("inventory_status", "failed", "1", execution_key="text-attempt-key", call_id="text-attempt-call", code="inventory_timeout"),
        _retry_step("inventory_status", "ok", "2", execution_key="text-attempt-key", call_id="text-attempt-call"),
        _retry_step("inventory_status", "failed", 1, execution_key="three-key", call_id="three-call", code="inventory_timeout"),
        _retry_step("inventory_status", "failed", 2, execution_key="three-key", call_id="three-call", code="inventory_unavailable"),
        _retry_step("inventory_status", "ok", 3, execution_key="three-key", call_id="three-call"),
        _retry_step("inventory_status", "failed", 1, execution_key="invalid-code-key", call_id="invalid-code-call", code="inventory_invalid"),
        _retry_step("inventory_status", "ok", 2, execution_key="invalid-code-key", call_id="invalid-code-call"),
        _retry_step("inventory_status", "failed", 1, execution_key="dict-status-key", call_id="dict-status-call", code="inventory_timeout"),
        _retry_step("inventory_status", "ok", 2, execution_key="dict-status-key", call_id="dict-status-call") | {"status": {"ok": True}},
        _retry_step("inventory_status", "failed", 1, execution_key="list-status-key", call_id="list-status-call", code="inventory_timeout"),
        _retry_step("inventory_status", "ok", 2, execution_key="list-status-key", call_id="list-status-call") | {"status": ["ok"]},
        _retry_step("inventory_status", "failed", 1, execution_key="list-code-key", call_id="list-code-call") | {"code": ["inventory_timeout"]},
        _retry_step("inventory_status", "ok", 2, execution_key="list-code-key", call_id="list-code-call"),
        _retry_step("inventory_status", "failed", True, execution_key="bool-first-key", call_id="bool-first-call", code="inventory_timeout"),
        _retry_step("inventory_status", "ok", 2, execution_key="bool-first-key", call_id="bool-first-call"),
        _retry_step("inventory_status", "failed", 1, execution_key="bool-retry-key", call_id="bool-retry-call", code="inventory_timeout"),
        _retry_step("inventory_status", "ok", True, execution_key="bool-retry-key", call_id="bool-retry-call"),
    ]

    rows = workbench_ui.tool_trace_rows(audit)
    linked = [(row["order"], row["retry_role"]) for row in rows if row["retry_role"]]

    assert linked == [(1, "首次失败"), (2, "重试"), (21, "首次失败"), (22, "重试")]
    assert rows[0]["retry_orders"] == [2]
    assert rows[0]["retry_link"] == (
        "首次失败（审计序号 1 · 失败 · 库存查询超时）；"
        "后续重试审计序号 2（成功 · 正常）"
    )
    assert rows[1]["retry_first_failure_order"] == 1
    assert rows[1]["retry_link"] == (
        "首次失败审计序号 1（失败 · 库存查询超时）；"
        "本次重试审计序号 2（成功 · 正常）"
    )
    assert rows[20]["retry_link"] == (
        "首次失败（审计序号 21 · 失败 · 库存查询超时）；"
        "后续重试审计序号 22（成功 · 正常 · 已复用）"
    )
    assert all(not row["retry_orders"] for row in rows if not row["retry_role"])

    serialized = str(rows)
    for hidden in (
        "valid-key", "valid-call", "same-key-call", "call-one", "key-one",
        "shared-call", "tool-key", "tool-call", "gap-key", "reject-key",
        "dup-key", "reuse-key", "break-key", "no-call-key", "text-attempt-key", "ev-stock",
        "three-key", "three-call", "invalid-code-key", "invalid-code-call",
        "dict-status-key", "dict-status-call", "list-status-key", "list-status-call",
        "list-code-key", "list-code-call", "bool-first-key", "bool-first-call",
        "bool-retry-key", "bool-retry-call",
    ):
        assert hidden not in serialized
    assert all(
        "call_id" not in row and "execution_key" not in row and "evidence_id" not in row
        for row in rows
    )


def test_retry_links_reject_contradictory_code_and_reused_flags():
    audit = [
        # A successful retry must carry code "ok".
        _retry_step("inventory_status", "failed", 1, execution_key="ok-code-key", call_id="ok-code-call", code="inventory_timeout"),
        _retry_step("inventory_status", "ok", 2, execution_key="ok-code-key", call_id="ok-code-call", code="inventory_unavailable"),
        _retry_step("inventory_status", "failed", 1, execution_key="blank-code-key", call_id="blank-code-call", code="inventory_timeout"),
        _retry_step("inventory_status", "ok", 2, execution_key="blank-code-key", call_id="blank-code-call", code="  "),
        _retry_step("inventory_status", "failed", 1, execution_key="none-code-key", call_id="none-code-call", code="inventory_timeout"),
        _retry_step("inventory_status", "ok", 2, execution_key="none-code-key", call_id="none-code-call") | {"code": None},
        _retry_step("inventory_status", "failed", 1, execution_key="list-code-key", call_id="list-code-call", code="inventory_timeout"),
        _retry_step("inventory_status", "ok", 2, execution_key="list-code-key", call_id="list-code-call") | {"code": ["ok"]},
        # A failed retry cannot carry code "ok" and must still have a code.
        _retry_step("inventory_status", "failed", 1, execution_key="failed-ok-key", call_id="failed-ok-call", code="inventory_timeout"),
        _retry_step("inventory_status", "failed", 2, execution_key="failed-ok-key", call_id="failed-ok-call", code="ok"),
        _retry_step("inventory_status", "failed", 1, execution_key="failed-blank-key", call_id="failed-blank-call", code="inventory_timeout"),
        _retry_step("inventory_status", "failed", 2, execution_key="failed-blank-key", call_id="failed-blank-call", code=""),
        _retry_step("inventory_status", "failed", 1, execution_key="failed-none-key", call_id="failed-none-call", code="inventory_timeout"),
        _retry_step("inventory_status", "failed", 2, execution_key="failed-none-key", call_id="failed-none-call") | {"code": None},
        _retry_step("inventory_status", "failed", 1, execution_key="failed-dict-key", call_id="failed-dict-call", code="inventory_timeout"),
        _retry_step("inventory_status", "failed", 2, execution_key="failed-dict-key", call_id="failed-dict-call") | {"code": {"ok": True}},
        # Failed rows cannot be marked reused.
        _retry_step("inventory_status", "failed", 1, execution_key="first-reused-key", call_id="first-reused-call", code="inventory_timeout", reused=True),
        _retry_step("inventory_status", "ok", 2, execution_key="first-reused-key", call_id="first-reused-call"),
        _retry_step("inventory_status", "failed", 1, execution_key="retry-reused-key", call_id="retry-reused-call", code="inventory_timeout"),
        _retry_step("inventory_status", "failed", 2, execution_key="retry-reused-key", call_id="retry-reused-call", code="inventory_unavailable", reused=True),
        # Explicit non-boolean reused values are untrusted.
        _retry_step("inventory_status", "failed", 1, execution_key="first-str-key", call_id="first-str-call", code="inventory_timeout") | {"reused": "false"},
        _retry_step("inventory_status", "ok", 2, execution_key="first-str-key", call_id="first-str-call"),
        _retry_step("inventory_status", "failed", 1, execution_key="first-int-key", call_id="first-int-call", code="inventory_timeout") | {"reused": 1},
        _retry_step("inventory_status", "ok", 2, execution_key="first-int-key", call_id="first-int-call"),
        _retry_step("inventory_status", "failed", 1, execution_key="first-none-key", call_id="first-none-call", code="inventory_timeout") | {"reused": None},
        _retry_step("inventory_status", "ok", 2, execution_key="first-none-key", call_id="first-none-call"),
        _retry_step("inventory_status", "failed", 1, execution_key="retry-str-key", call_id="retry-str-call", code="inventory_timeout"),
        _retry_step("inventory_status", "ok", 2, execution_key="retry-str-key", call_id="retry-str-call") | {"reused": "true"},
        _retry_step("inventory_status", "failed", 1, execution_key="retry-int-key", call_id="retry-int-call", code="inventory_timeout"),
        _retry_step("inventory_status", "ok", 2, execution_key="retry-int-key", call_id="retry-int-call") | {"reused": 1},
        _retry_step("inventory_status", "failed", 1, execution_key="retry-zero-key", call_id="retry-zero-call", code="inventory_timeout"),
        _retry_step("inventory_status", "ok", 2, execution_key="retry-zero-key", call_id="retry-zero-call") | {"reused": 0},
        _retry_step("inventory_status", "failed", 1, execution_key="retry-none-key", call_id="retry-none-call", code="inventory_timeout"),
        _retry_step("inventory_status", "ok", 2, execution_key="retry-none-key", call_id="retry-none-call") | {"reused": None},
        # Positives stay linked.
        _retry_step("inventory_status", "failed", 1, execution_key="positive-reuse-key", call_id="positive-reuse-call", code="inventory_timeout"),
        _retry_step("inventory_status", "ok", 2, execution_key="positive-reuse-key", call_id="positive-reuse-call", reused=True),
        _retry_step("inventory_status", "failed", 1, execution_key="positive-fail-key", call_id="positive-fail-call", code="inventory_timeout"),
        _retry_step("inventory_status", "failed", 2, execution_key="positive-fail-key", call_id="positive-fail-call", code="inventory_unavailable"),
    ]
    omitted_first = _retry_step(
        "inventory_status", "failed", 1,
        execution_key="positive-omitted-key", call_id="positive-omitted-call",
        code="inventory_timeout",
    )
    omitted_retry = _retry_step(
        "inventory_status", "ok", 2,
        execution_key="positive-omitted-key", call_id="positive-omitted-call",
    )
    omitted_first.pop("reused")
    omitted_retry.pop("reused")
    audit.extend([omitted_first, omitted_retry])

    rows = workbench_ui.tool_trace_rows(audit)
    linked = [(row["order"], row["retry_role"]) for row in rows if row["retry_role"]]

    assert linked == [
        (35, "首次失败"), (36, "重试"),
        (37, "首次失败"), (38, "重试"),
        (39, "首次失败"), (40, "重试"),
    ]
    assert rows[34]["retry_link"] == (
        "首次失败（审计序号 35 · 失败 · 库存查询超时）；"
        "后续重试审计序号 36（成功 · 正常 · 已复用）"
    )
    assert rows[36]["retry_link"] == (
        "首次失败（审计序号 37 · 失败 · 库存查询超时）；"
        "后续重试审计序号 38（失败 · 库存服务不可用）"
    )
    assert rows[38]["retry_link"] == (
        "首次失败（审计序号 39 · 失败 · 库存查询超时）；"
        "后续重试审计序号 40（成功 · 正常）"
    )
    assert all(not row["retry_orders"] for row in rows if not row["retry_role"])

    serialized = str(rows)
    for hidden in (
        "ok-code-key", "ok-code-call", "blank-code-key", "none-code-key",
        "list-code-key", "failed-ok-key", "failed-blank-key", "failed-none-key",
        "failed-dict-key", "first-reused-key", "retry-reused-key",
        "first-str-key", "first-int-key", "first-none-key", "retry-str-key",
        "retry-int-key", "retry-zero-key", "retry-none-key",
        "positive-reuse-key", "positive-fail-key", "positive-omitted-key",
    ):
        assert hidden not in serialized


def test_apptest_synthetic_fail_then_success_marks_audit_orders_and_redacts(monkeypatch):
    hidden_key = "private-execution-key"
    hidden_call = "private-call-id"
    hidden_code = "private-raw-code"
    hidden_payload = "private-tool-payload"
    report = _report(
        task_id="report-retry-demo",
        audit=[
            _retry_step(
                "inventory_status", "failed", 1,
                execution_key=hidden_key, call_id=hidden_call,
                code="inventory_timeout",
            ) | {"arguments": {"secret": hidden_payload}},
            _retry_step(
                "inventory_status", "ok", 2,
                execution_key=hidden_key, call_id=hidden_call,
                evidence_id="ev-stock",
            ) | {"payload": hidden_payload},
            _retry_step(
                "inventory_status", "failed", 1,
                execution_key="", call_id="unlinked-call",
                code=hidden_code,
            ),
        ],
    )
    fake = FakeWorkbenchAPI(threads_enabled=False, next_report=report)
    app = _open_app(monkeypatch, fake)
    app.text_input[0].input(TRACE_ANALYST_TOKEN).run()
    next(button for button in app.button if button.label == "生成报告").click().run()

    assert not app.exception
    assert not app.error
    markdown = [item.value for item in app.markdown]
    assert "**1. 库存快照** · 失败 · 10.00 ms · 首次失败" in markdown
    assert "**2. 库存快照** · 成功 · 10.00 ms · 重试" in markdown
    assert "**3. 库存快照** · 失败 · 10.00 ms" in markdown
    captions = [item.value for item in app.caption]
    assert (
        "重试关联：首次失败（审计序号 1 · 失败 · 库存查询超时）；"
        "后续重试审计序号 2（成功 · 正常）"
    ) in captions
    assert (
        "重试关联：首次失败审计序号 1（失败 · 库存查询超时）；"
        "本次重试审计序号 2（成功 · 正常）"
    ) in captions

    _select_call(app, 1)
    selected = _rendered_text(app)
    assert "**第 2 条调用依据** · 库存快照 · 成功" in selected
    assert (
        "重试关联：首次失败审计序号 1（失败 · 库存查询超时）；"
        "本次重试审计序号 2（成功 · 正常）"
    ) in selected
    rendered = _all_text(app)
    for hidden in (hidden_key, hidden_call, hidden_code, hidden_payload, "ev-stock"):
        assert hidden not in rendered


@pytest.mark.parametrize(
    "retry_succeeds",
    [True, False],
    ids=["fail-then-success", "fail-then-fail"],
)
def test_apptest_070f_workflow_marks_first_failure_and_retry(
    harness, monkeypatch, retry_succeeds,
):
    original_execute = harness.tools.execute
    failed_once = {"value": False}

    def flaky_execute(params):
        if isinstance(params, inventory_status) and not failed_once["value"]:
            failed_once["value"] = True
            raise ToolFailure("inventory_timeout")
        return original_execute(params)

    monkeypatch.setattr(harness.tools, "execute", flaky_execute)
    harness.tools.fail_inventory = not retry_succeeds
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

    assert not app.exception
    assert not app.error
    assert failed_once["value"] is True
    puts = harness.requests("PUT")
    assert len(puts) == 1
    thread_id = puts[0]["path"].split("/")[3]
    run_id = puts[0]["path"].split("/")[5]
    report = _run_row(harness, thread_id, run_id)["report"]
    inventory_steps = [
        step for step in report["audit"] if step["tool"] == "inventory_status"
    ]
    assert len(inventory_steps) == 2
    assert [(step["attempt"], step["status"], step["code"]) for step in inventory_steps] == [
        (1, "failed", "inventory_timeout"),
        (2, "ok", "ok") if retry_succeeds else (2, "failed", "inventory_unavailable"),
    ]
    assert inventory_steps[0]["execution_key"] == inventory_steps[1]["execution_key"]
    assert inventory_steps[0]["call_id"] == inventory_steps[1]["call_id"]

    markdown = [item.value for item in app.markdown]
    first_line = next(
        line for line in markdown if line.startswith("**2. 库存快照** · 失败 · ")
    )
    retry_line = next(
        line for line in markdown
        if line.startswith(
            f"**3. 库存快照** · {'成功' if retry_succeeds else '失败'} · "
        )
    )
    assert first_line.endswith(" · 首次失败")
    assert retry_line.endswith(" · 重试")
    retry_result = "成功 · 正常" if retry_succeeds else "失败 · 库存服务不可用"
    rendered = _all_text(app)
    assert (
        "重试关联：首次失败（审计序号 2 · 失败 · 库存查询超时）；"
        f"后续重试审计序号 3（{retry_result}）"
    ) in rendered
    assert (
        "重试关联：首次失败审计序号 2（失败 · 库存查询超时）；"
        f"本次重试审计序号 3（{retry_result}）"
    ) in rendered

    hidden = [
        ANALYST_TOKEN,
        thread_id,
        *_evidence_hidden([{"report": report}]),
    ]
    _assert_no_leak(app, hidden)


def test_apptest_reused_fail_then_success_workflow_keeps_first_failure_evidence_empty(
    harness, monkeypatch,
):
    interruption = _arm_interruption(monkeypatch, "inventory_status")
    original_execute = harness.tools.execute
    failed_once = {"value": False}

    def flaky_execute(params):
        if isinstance(params, inventory_status) and not failed_once["value"]:
            failed_once["value"] = True
            raise ToolFailure("inventory_timeout")
        return original_execute(params)

    monkeypatch.setattr(harness.tools, "execute", flaky_execute)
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

    assert not app.exception
    assert failed_once["value"] is True
    assert interruption == {"armed": False, "fired": 1, "tool": "inventory_status"}
    puts = harness.requests("PUT")
    assert len(puts) == 1 and puts[0]["status"] == 500
    thread_id = puts[0]["path"].split("/")[3]
    run_id = puts[0]["path"].split("/")[5]

    app.run()
    app.run()
    assert not app.exception
    assert not app.error
    _click(app, "继续任务")
    assert not app.exception
    assert not app.error

    report = _run_row(harness, thread_id, run_id)["report"]
    assert len(report["audit"]) == 4
    assert report["retries"] == 1
    assert report["reused_results"] == 1
    inventory_steps = [
        step for step in report["audit"] if step["tool"] == "inventory_status"
    ]
    assert [
        (step["attempt"], step["status"], step["code"], step["reused"])
        for step in inventory_steps
    ] == [
        (1, "failed", "inventory_timeout", False),
        (2, "ok", "ok", True),
    ]

    rows = workbench_ui.tool_trace_rows(
        report["audit"], report["evidence"], report["sections"],
    )
    links = workbench_ui.evidence_links(
        report["audit"], report["evidence"], report["sections"],
    )["calls"]
    assert [
        (row["order"], row["status"], row["retry_role"], row["reused"])
        for row in rows
    ] == [
        (1, "成功", None, False),
        (2, "失败", "首次失败", False),
        (3, "成功", "重试", True),
        (4, "成功", None, False),
    ]
    assert rows[1]["evidence"] is None
    assert rows[1]["adoption"] == "未纳入（该次调用未成功，不参与报告采纳）"
    assert rows[1]["retry_orders"] == [3]
    assert rows[2]["retry_first_failure_order"] == 2
    assert rows[2]["evidence"] is not None
    assert rows[2]["evidence"]["source_type"] == "api"
    assert rows[2]["evidence"]["data"]["sku"] == "C300"
    assert links[1]["matched"] is False
    assert links[1]["reason"] == "not_ok"
    assert links[2]["matched"] is True
    assert links[2]["section_title"] == "库存快照"

    markdown = [item.value for item in app.markdown]
    first_failure_line = next(
        line for line in markdown if line.startswith("**2. 库存快照** · 失败 · ")
    )
    assert first_failure_line.endswith(" · 首次失败")
    retry_line = next(
        line for line in markdown if line.startswith("**3. 库存快照** · 成功 · 已复用")
    )
    assert retry_line.endswith(" · 重试")
    assert sum("已复用" in line for line in markdown if line.startswith("**")) == 1

    captions = [item.value for item in app.caption]
    assert "共 4 条审计记录 · 成功 3 · 拒绝 0 · 失败 1 · 其中已确认复用 1 条" in captions
    assert "重试 1 次 · 恢复时复用结果 1 条" in captions
    assert (
        "重试关联：首次失败（审计序号 2 · 失败 · 库存查询超时）；"
        "后续重试审计序号 3（成功 · 正常 · 已复用）"
    ) in captions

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
    assert not app.exception
    assert not app.error
    _assert_no_work_side_effects(harness, baseline)
    selected = _rendered_text(app)
    assert "**第 2 条调用依据** · 库存快照 · 失败" in selected
    assert "采纳判定：未采纳（该次调用未成功）" in selected
    assert "对应依据：库存 HTTP API" not in selected

    _select_call(app, 2)
    assert not app.exception
    assert not app.error
    _assert_no_work_side_effects(harness, baseline)
    selected = _rendered_text(app)
    assert "**第 3 条调用依据** · 库存快照 · 成功" in selected
    assert "对应报告章节：第 2 节 · 库存快照" in selected
    assert "对应依据：库存 HTTP API" in selected
    assert (
        "重试关联：首次失败审计序号 2（失败 · 库存查询超时）；"
        "本次重试审计序号 3（成功 · 正常 · 已复用）"
    ) in selected

    _click(app, "定位对应章节")
    assert not app.exception
    assert not app.error
    _assert_no_work_side_effects(harness, baseline)
    assert "▶ 当前定位章节" in [item.value for item in app.caption]
    assert next(
        expander for expander in app.expander if expander.label == "库存 HTTP API"
    ).proto.expanded is True
    assert next(
        expander for expander in app.expander if expander.label == "PostgreSQL 销售汇总"
    ).proto.expanded is False
    assert next(
        expander for expander in app.expander if expander.label == "仓库制度原文"
    ).proto.expanded is False


def test_apptest_abnormal_retry_groups_stay_unlinked_and_redact(monkeypatch):
    hidden_keys = [
        "private-three-key", "private-three-call",
        "private-invalid-key", "private-invalid-call",
        "private-list-key", "private-list-call",
        "private-dict-key", "private-dict-call",
        "private-bool-key", "private-bool-call",
    ]
    report = _report(
        task_id="report-retry-abnormal",
        audit=[
            _retry_step("inventory_status", "failed", 1, execution_key=hidden_keys[0], call_id=hidden_keys[1], code="inventory_timeout"),
            _retry_step("inventory_status", "failed", 2, execution_key=hidden_keys[0], call_id=hidden_keys[1], code="inventory_unavailable"),
            _retry_step("inventory_status", "ok", 3, execution_key=hidden_keys[0], call_id=hidden_keys[1]),
            _retry_step("inventory_status", "failed", 1, execution_key=hidden_keys[2], call_id=hidden_keys[3], code="inventory_invalid"),
            _retry_step("inventory_status", "ok", 2, execution_key=hidden_keys[2], call_id=hidden_keys[3]),
            _retry_step("inventory_status", "failed", 1, execution_key=hidden_keys[4], call_id=hidden_keys[5], code="inventory_timeout"),
            _retry_step("inventory_status", "ok", 2, execution_key=hidden_keys[4], call_id=hidden_keys[5]) | {"status": ["ok"]},
            _retry_step("inventory_status", "failed", 1, execution_key=hidden_keys[6], call_id=hidden_keys[7], code="inventory_timeout"),
            _retry_step("inventory_status", "ok", 2, execution_key=hidden_keys[6], call_id=hidden_keys[7]) | {"status": {"ok": True}},
            _retry_step("inventory_status", "failed", True, execution_key=hidden_keys[8], call_id=hidden_keys[9], code="inventory_timeout"),
            _retry_step("inventory_status", "ok", 2, execution_key=hidden_keys[8], call_id=hidden_keys[9]),
        ],
    )
    fake = FakeWorkbenchAPI(threads_enabled=False, next_report=report)
    app = _open_app(monkeypatch, fake)
    app.text_input[0].input(TRACE_ANALYST_TOKEN).run()
    next(button for button in app.button if button.label == "生成报告").click().run()

    assert not app.exception
    assert not app.error
    markdown = [item.value for item in app.markdown]
    assert not any(
        line.endswith(" · 首次失败") or line.endswith(" · 重试")
        for line in markdown
    )
    rendered = _all_text(app)
    assert "重试关联：" not in rendered
    for hidden in (
        *hidden_keys,
        "inventory_invalid", "inventory_timeout", "inventory_unavailable",
        "['ok']", "{'ok': True}",
    ):
        assert hidden not in rendered

    _select_call(app, 0)
    selected = _rendered_text(app)
    assert "重试关联：" not in selected


def test_apptest_contradictory_retry_groups_stay_unlinked_and_redact(monkeypatch):
    hidden_keys = [
        "private-ok-code-key", "private-ok-code-call",
        "private-failed-ok-key", "private-failed-ok-call",
        "private-first-reused-key", "private-first-reused-call",
        "private-retry-reused-key", "private-retry-reused-call",
        "private-first-str-key", "private-first-str-call",
        "private-retry-str-key", "private-retry-str-call",
        "private-list-code-key", "private-list-code-call",
        "private-none-code-key", "private-none-code-call",
    ]
    report = _report(
        task_id="report-retry-contradictory",
        audit=[
            _retry_step("inventory_status", "failed", 1, execution_key=hidden_keys[0], call_id=hidden_keys[1], code="inventory_timeout"),
            _retry_step("inventory_status", "ok", 2, execution_key=hidden_keys[0], call_id=hidden_keys[1], code="inventory_unavailable"),
            _retry_step("inventory_status", "failed", 1, execution_key=hidden_keys[2], call_id=hidden_keys[3], code="inventory_timeout"),
            _retry_step("inventory_status", "failed", 2, execution_key=hidden_keys[2], call_id=hidden_keys[3], code="ok"),
            _retry_step("inventory_status", "failed", 1, execution_key=hidden_keys[4], call_id=hidden_keys[5], code="inventory_timeout", reused=True),
            _retry_step("inventory_status", "ok", 2, execution_key=hidden_keys[4], call_id=hidden_keys[5]),
            _retry_step("inventory_status", "failed", 1, execution_key=hidden_keys[6], call_id=hidden_keys[7], code="inventory_timeout"),
            _retry_step("inventory_status", "failed", 2, execution_key=hidden_keys[6], call_id=hidden_keys[7], code="inventory_unavailable", reused=True),
            _retry_step("inventory_status", "failed", 1, execution_key=hidden_keys[8], call_id=hidden_keys[9], code="inventory_timeout") | {"reused": "false"},
            _retry_step("inventory_status", "ok", 2, execution_key=hidden_keys[8], call_id=hidden_keys[9]),
            _retry_step("inventory_status", "failed", 1, execution_key=hidden_keys[10], call_id=hidden_keys[11], code="inventory_timeout"),
            _retry_step("inventory_status", "ok", 2, execution_key=hidden_keys[10], call_id=hidden_keys[11]) | {"reused": "true"},
            _retry_step("inventory_status", "failed", 1, execution_key=hidden_keys[12], call_id=hidden_keys[13], code="inventory_timeout"),
            _retry_step("inventory_status", "ok", 2, execution_key=hidden_keys[12], call_id=hidden_keys[13]) | {"code": ["ok"]},
            _retry_step("inventory_status", "failed", 1, execution_key=hidden_keys[14], call_id=hidden_keys[15], code="inventory_timeout"),
            _retry_step("inventory_status", "ok", 2, execution_key=hidden_keys[14], call_id=hidden_keys[15]) | {"code": None},
        ],
    )
    fake = FakeWorkbenchAPI(threads_enabled=False, next_report=report)
    app = _open_app(monkeypatch, fake)
    app.text_input[0].input(TRACE_ANALYST_TOKEN).run()
    next(button for button in app.button if button.label == "生成报告").click().run()

    assert not app.exception
    assert not app.error
    markdown = [item.value for item in app.markdown]
    assert not any(
        line.endswith(" · 首次失败") or line.endswith(" · 重试")
        for line in markdown
    )
    rendered = _all_text(app)
    assert "重试关联：" not in rendered
    for hidden in (
        *hidden_keys,
        "inventory_timeout", "inventory_unavailable", "['ok']", "None",
    ):
        assert hidden not in rendered

    _select_call(app, 0)
    selected = _rendered_text(app)
    assert "重试关联：" not in selected


def test_apptest_reused_retry_marks_reuse_without_leaking_keys(monkeypatch):
    hidden_key = "private-reuse-key"
    hidden_call = "private-reuse-call"
    report = _report(
        task_id="report-retry-reuse",
        audit=[
            _retry_step("inventory_status", "failed", 1, execution_key=hidden_key, call_id=hidden_call, code="inventory_timeout"),
            _retry_step("inventory_status", "ok", 2, execution_key=hidden_key, call_id=hidden_call, reused=True, evidence_id="ev-stock"),
        ],
    )
    fake = FakeWorkbenchAPI(threads_enabled=False, next_report=report)
    app = _open_app(monkeypatch, fake)
    app.text_input[0].input(TRACE_ANALYST_TOKEN).run()
    next(button for button in app.button if button.label == "生成报告").click().run()

    assert not app.exception
    assert not app.error
    markdown = [item.value for item in app.markdown]
    assert "**1. 库存快照** · 失败 · 10.00 ms · 首次失败" in markdown
    assert "**2. 库存快照** · 成功 · 已复用 · 原记录耗时 10.00 ms · 重试" in markdown
    rendered = _all_text(app)
    assert (
        "重试关联：首次失败（审计序号 1 · 失败 · 库存查询超时）；"
        "后续重试审计序号 2（成功 · 正常 · 已复用）"
    ) in rendered

    _select_call(app, 1)
    selected = _rendered_text(app)
    assert (
        "重试关联：首次失败审计序号 1（失败 · 库存查询超时）；"
        "本次重试审计序号 2（成功 · 正常 · 已复用）"
    ) in selected
    for hidden in (hidden_key, hidden_call):
        assert hidden not in rendered
        assert hidden not in selected


def test_apptest_retry_markers_isolated_across_call_selection_and_runs(monkeypatch):
    run_a = _report(
        task_id="run-a",
        audit=[
            _retry_step("inventory_status", "failed", 1, execution_key="a-key", call_id="a-call", code="inventory_timeout"),
            _retry_step("inventory_status", "ok", 2, execution_key="a-key", call_id="a-call", evidence_id="ev-stock"),
            _retry_step("sales_summary", "ok", 1, execution_key="a-other-key", call_id="a-other-call", evidence_id="ev-sales"),
        ],
    )
    run_b = _report(
        task_id="run-b",
        audit=[
            _retry_step("inventory_status", "failed", 1, execution_key="b-key", call_id="b-call", code="inventory_invalid"),
            _retry_step("inventory_status", "ok", 2, execution_key="b-key", call_id="b-call", evidence_id="ev-stock"),
        ],
    )
    run_c = _report(
        task_id="run-c",
        audit=[
            _retry_step("inventory_status", "failed", 1, execution_key="c-key", call_id="c-call", code="inventory_timeout"),
        ],
    )
    runs = {
        "thread-demo": [
            {"run_id": "run-a", "task": {"kind": "overview"}, "report": run_a},
            {"run_id": "run-b", "task": {"kind": "overview"}, "report": run_b},
        ],
        "thread-two": [
            {"run_id": "run-c", "task": {"kind": "overview"}, "report": run_c},
        ],
    }
    fake = FakeWorkbenchAPI(threads_enabled=True, runs=runs)
    app = _open_app(monkeypatch, fake)
    app.text_input[0].input(TRACE_ANALYST_TOKEN).run()

    assert not app.exception
    assert not app.error
    rendered = _rendered_text(app)
    assert "重试关联：" in rendered
    markdown = [item.value for item in app.markdown]
    assert "**1. 库存快照** · 失败 · 10.00 ms · 首次失败" in markdown
    assert "**2. 库存快照** · 成功 · 10.00 ms · 重试" in markdown
    assert "**3. 销售汇总** · 成功 · 10.00 ms" in markdown

    _select_call(app, 2)
    selected = _rendered_text(app)
    assert "**第 3 条调用依据** · 销售汇总 · 成功" in selected
    captions = [item.value for item in app.caption]
    last_summary = max(index for index, value in enumerate(captions) if value.startswith("结果摘要："))
    assert not any(
        value.startswith("重试关联：") for value in captions[last_summary + 1:]
    )

    _select_call(app, 1)
    selected = _rendered_text(app)
    panel_link = (
        "重试关联：首次失败审计序号 1（失败 · 库存查询超时）；"
        "本次重试审计序号 2（成功 · 正常）"
    )
    captions = [item.value for item in app.caption]
    last_summary = max(index for index, value in enumerate(captions) if value.startswith("结果摘要："))
    assert panel_link in captions[last_summary + 1:]

    next(box for box in app.selectbox if box.label == "会话记录").select("run-b").run()
    assert not app.exception
    assert not app.error
    rendered = _rendered_text(app)
    assert "重试关联：" not in rendered
    markdown = [item.value for item in app.markdown]
    assert not any(
        line.endswith(" · 首次失败") or line.endswith(" · 重试")
        for line in markdown
    )

    next(box for box in app.selectbox if box.label == "当前会话").select("thread-two").run()
    assert not app.exception
    assert not app.error
    rendered = _rendered_text(app)
    assert "重试关联：" not in rendered

    next(box for box in app.selectbox if box.label == "当前会话").select("thread-demo").run()
    assert not app.exception
    assert not app.error
    next(box for box in app.selectbox if box.label == "会话记录").select("run-a").run()
    assert not app.exception
    assert not app.error
    rendered = _rendered_text(app)
    assert "重试关联：" in rendered
    for hidden in (
        "a-key", "a-call", "a-other-key", "a-other-call",
        "b-key", "b-call", "c-key", "c-call",
    ):
        assert hidden not in rendered
