"""EA-073: strict retry links and redaction in the workbench tool trace."""

from __future__ import annotations

from fastapi.testclient import TestClient
import httpx
import pytest

from enterprise_rag.apps.enterprise_agent import ui as workbench_ui
from enterprise_rag.apps.enterprise_agent.contracts import inventory_status
from enterprise_rag.apps.enterprise_agent.tools import ToolFailure

from test_comparison_rehearsal import _submit
from test_overview_failure_rehearsal import OVERVIEW_QUESTION, OverviewFailureHarness
from test_workbench_api import (
    ANALYST_TOKEN,
    _FakeRedisFactory,
    _all_text,
    _assert_no_leak,
    _click,
    _evidence_hidden,
)
from test_workbench_resume import _run_row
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
    with TestClient(app) as client:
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
    ):
        assert hidden not in serialized
    assert all(
        "call_id" not in row and "execution_key" not in row and "evidence_id" not in row
        for row in rows
    )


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
