"""Synthetic Streamlit workbench checks for the EA-037 tool call trace."""

from __future__ import annotations

from hashlib import sha256
from pathlib import Path

import httpx
import pytest

from enterprise_rag.apps.enterprise_agent import ui as workbench_ui
from test_workbench_api import _click
from test_workbench_resume import (
    OVERVIEW_QUESTION,
    _arm_interruption,
    _login_overview,
    _run_row,
    harness,
)

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "src/enterprise_rag/apps/enterprise_agent/ui.py"
ENDPOINT = "http://workbench-trace.test"
ANALYST_TOKEN = "analyst-demo-token"
VIEWER_TOKEN = "viewer-demo-token"
FORBIDDEN_TOKEN = "forbidden-demo-token"
HIDDEN_KEY = "do-not-display-key"
HIDDEN_CALL = "do-not-display-call"
HIDDEN_SENSITIVE_CODE = "secret-sensitive-code"
_UNSET = object()


def _evidence() -> list[dict]:
    return [
        {
            "source_type": "sql",
            "evidence_id": "ev-sales",
            "snapshot": "demo-snapshot",
            "data": {"revenue_cents": 145000},
        },
        {
            "source_type": "api",
            "evidence_id": "ev-stock",
            "snapshot": "demo-snapshot",
            "data": {"sku": "A100", "on_hand": 24},
        },
        {
            "source_type": "document",
            "evidence_id": "ev-policy",
            "snapshot": "demo-snapshot",
            "document": {
                "source_id": "doc-demo",
                "locator": {
                    "start_line": 1,
                    "end_line": 2,
                    "version_id": "doc-version-demo",
                    "unit_id": "unit-demo",
                },
            },
        },
    ]


def _sections() -> list[dict]:
    return [
        {"title": "销售汇总", "text": "合成销售额 ¥1,450.00", "evidence_id": "ev-sales"},
        {"title": "库存快照", "text": "合成在库 24 件", "evidence_id": "ev-stock"},
        {"title": "仓库制度", "text": "合成制度要求 24 小时内登记差异。", "evidence_id": "ev-policy"},
    ]


def _audit() -> list[dict]:
    return [
        {
            "call_id": HIDDEN_CALL,
            "tool": "sales_summary",
            "status": "ok",
            "code": "ok",
            "elapsed_ms": 12.5,
            "attempt": 1,
            "evidence_id": "ev-sales",
            "execution_key": HIDDEN_KEY,
        },
        {
            "call_id": "call-two",
            "tool": "inventory_status",
            "status": "failed",
            "code": "inventory_timeout",
            "elapsed_ms": 300.0,
            "attempt": 1,
        },
        {
            "call_id": "call-three",
            "tool": "inventory_status",
            "status": "ok",
            "code": "ok",
            "elapsed_ms": 25.0,
            "attempt": 2,
            "evidence_id": "ev-stock",
        },
        {
            "call_id": "call-four",
            "tool": "warehouse_policy",
            "status": "rejected",
            "code": "already_obtained",
            "elapsed_ms": 0.5,
            "attempt": 1,
        },
    ]


def _report(*, task_id: str = "report-demo-one", audit=_UNSET, status: str = "completed",
            stop_reason: str = "done", sections=_UNSET, evidence=_UNSET,
            missing_tools=_UNSET, agent_steps=_UNSET) -> dict:
    return {
        "task_id": task_id,
        "status": status,
        "stop_reason": stop_reason,
        "sections": _sections() if sections is _UNSET else sections,
        "evidence": _evidence() if evidence is _UNSET else evidence,
        "missing_tools": [] if missing_tools is _UNSET else missing_tools,
        "audit": _audit() if audit is _UNSET else audit,
        "model_calls": 2,
        "dropped_calls": 0,
        "elapsed_ms": 1500.0,
        "input_tokens": 10,
        "output_tokens": 20,
        "agent_steps": [] if agent_steps is _UNSET else agent_steps,
        "retries": 0,
        "reused_results": 0,
    }


def _denied_report() -> dict:
    return _report(
        task_id="report-demo-denied",
        status="denied",
        stop_reason="permission_denied",
        sections=[],
        evidence=[],
        missing_tools=["sales_summary", "inventory_status", "warehouse_policy"],
        audit=[{
            "call_id": "call-denied",
            "tool": "authorize_task",
            "status": "rejected",
            "code": "permission_denied",
            "elapsed_ms": 0.0,
            "attempt": 1,
        }],
    )


class FakeWorkbenchAPI:
    """In-memory stand-in for the EnterpriseAgent API used by the Streamlit UI."""

    def __init__(self, *, threads_enabled: bool = False, runs: dict | None = None,
                 next_report: dict | None = None):
        self.threads_enabled = threads_enabled
        if runs is None:
            runs = {
                "thread-demo": [{
                    "run_id": "run-old",
                    "task": {"kind": "overview"},
                    "report": _report(
                        task_id="run-old",
                        audit=[{
                            "call_id": "call-old",
                            "tool": "sales_summary",
                            "status": "ok",
                            "code": "ok",
                            "elapsed_ms": 10.0,
                            "attempt": 1,
                            "evidence_id": "ev-sales",
                        }],
                    ),
                }],
            }
        self.runs = runs
        self.threads = {
            thread_id: {"thread_id": thread_id, "created_at": "2026-06-01T09:00:00"}
            for thread_id in self.runs
        }
        self.next_report = next_report if next_report is not None else _report(task_id="report-new")
        self.requests: list[tuple[str, str]] = []

    def _role(self, headers: dict) -> str | None:
        token = str(headers.get("Authorization", "")).removeprefix("Bearer ")
        if token == ANALYST_TOKEN:
            return "analyst"
        if token == VIEWER_TOKEN:
            return "viewer"
        if token == FORBIDDEN_TOKEN:
            return "forbidden"
        return None

    def __call__(self, method: str, url: str, **kwargs) -> httpx.Response:
        path = url.removeprefix(ENDPOINT)
        self.requests.append((method, path))
        role = self._role(kwargs.get("headers") or {})
        if path == "/agent/session":
            if role == "forbidden":
                return httpx.Response(403, json={})
            if role is None:
                return httpx.Response(401, json={})
            return httpx.Response(200, json={"role": role, "threads_enabled": self.threads_enabled})
        if role is None:
            return httpx.Response(401, json={})
        if path == "/agent/threads" and method == "GET":
            return httpx.Response(200, json=list(self.threads.values()))
        if path == "/agent/threads" and method == "POST":
            self.runs.setdefault("thread-new", [])
            self.threads.setdefault(
                "thread-new", {"thread_id": "thread-new", "created_at": "2026-06-01T09:00:00"}
            )
            return httpx.Response(200, json={"thread_id": "thread-new"})
        parts = path.strip("/").split("/")
        if len(parts) >= 4 and parts[:2] == ["agent", "threads"] and parts[3] == "runs":
            thread_id = parts[2]
            if method == "GET" and len(parts) == 4:
                return httpx.Response(200, json=self.runs.get(thread_id, []))
            if method == "PUT" and len(parts) == 5:
                run_id = parts[4]
                report = dict(self.next_report)
                report["task_id"] = run_id
                self.runs.setdefault(thread_id, []).insert(0, {
                    "run_id": run_id,
                    "task": {"kind": "overview"},
                    "report": report,
                })
                return httpx.Response(200, json={})
        if path == "/agent/tasks" and method == "POST":
            if role == "viewer":
                return httpx.Response(200, json=_denied_report())
            return httpx.Response(200, json=self.next_report)
        if path == "/agent/demo/policy":
            return httpx.Response(200, json={})
        if path.startswith("/agent/sources/"):
            _empty, _agent, _sources, source_id, version_id, unit_id = path.split("/")
            source_text = "合成制度原文"
            return httpx.Response(200, json={
                "document_id": source_id,
                "version_id": version_id,
                "unit_id": unit_id,
                "parser_profile_id": "parser-demo",
                "source_text": source_text,
                "text_sha256": sha256(source_text.encode("utf-8")).hexdigest(),
                "page": None,
                "page_label": None,
                "heading_path": [],
                "start_line": None,
                "end_line": None,
                "paragraphs": [],
            })
        return httpx.Response(404, json={})


def _rendered_text(app) -> str:
    chunks = []
    for attribute in (
        "title", "header", "subheader", "markdown", "caption", "text", "json",
        "success", "warning", "info", "error", "code",
    ):
        for element in getattr(app, attribute, []):
            value = getattr(element, "value", None)
            if value is not None:
                chunks.append(str(value))
    return "\n".join(chunks)


def _open_app(monkeypatch, fake: FakeWorkbenchAPI):
    AppTest = pytest.importorskip("streamlit.testing.v1").AppTest
    monkeypatch.setenv("ENTERPRISE_AGENT_API_URL", ENDPOINT)
    monkeypatch.setattr(httpx.Client, "request", fake)
    return AppTest.from_file(str(APP)).run()


def _select_call(app, index: int):
    box = next(box for box in app.selectbox if box.label == "查看单次调用依据")
    box.select_index(index).run()


def test_tool_trace_rows_match_adoption_and_redact():
    audit = _audit() + [
        {
            "call_id": "call-five",
            "tool": "warehouse_policy",
            "status": "ok",
            "code": "ok",
            "elapsed_ms": 8.0,
            "attempt": 2,
            "evidence_id": "ev-policy",
            "reused": True,
        },
        {
            "call_id": "call-six",
            "tool": "custom_tool",
            "status": "ok",
            "code": "ok",
            "elapsed_ms": 1.0,
            "evidence_id": "ev-stock",
        },
    ]

    rows = workbench_ui.tool_trace_rows(audit, _evidence(), _sections())

    assert [row["order"] for row in rows] == [1, 2, 3, 4, 5, 6]
    assert [row["tool"] for row in rows] == ["销售汇总", "库存快照", "库存快照", "仓库制度", "仓库制度", "未知工具"]
    assert [row["status"] for row in rows] == ["成功", "失败", "成功", "已拒绝", "成功", "成功"]
    assert rows[0]["elapsed"] == "12.50 ms"
    assert rows[0]["summary"] == "销售汇总结果已纳入报告"
    assert rows[0]["adoption"] == "已纳入报告"
    assert rows[0]["evidence"]["source_type"] == "sql"
    assert rows[1]["evidence"] is None
    assert rows[1]["match_reason"] == "该次调用未成功，不参与报告采纳"
    assert rows[1]["summary"] == "库存服务超时，未取得有效结果"
    assert rows[2]["evidence"]["data"]["sku"] == "A100"
    assert rows[2]["summary"] == "库存快照结果已纳入报告"
    assert rows[3]["evidence"] is None
    assert rows[3]["summary"] == "该依据已取得，未重复运行"
    assert rows[4]["summary"] == "已复用保存结果并纳入报告"
    assert rows[4]["evidence"]["source_type"] == "document"
    assert rows[5]["evidence"] is None
    assert rows[5]["summary"] == "工具调用成功，无法确认报告采纳"

    serialized = str(rows)
    for hidden in (HIDDEN_KEY, HIDDEN_CALL, "ev-sales", "ev-stock", "ev-policy", "call-two"):
        assert hidden not in serialized
    assert all(
        "call_id" not in row and "execution_key" not in row and "evidence_id" not in row
        for row in rows
    )
    assert workbench_ui.tool_trace_rows([]) == []


def test_tool_trace_rows_handle_missing_fields_and_unknown_codes():
    audit = [
        {"tool": "sales_summary", "status": "ok", "code": HIDDEN_SENSITIVE_CODE},
        {
            "tool": "inventory_status",
            "status": "failed",
            "code": HIDDEN_SENSITIVE_CODE,
            "elapsed_ms": 0.0,
            "attempt": "bad",
        },
        {"tool": "warehouse_policy", "status": "unexpected", "elapsed_ms": None},
        "not-a-dict",
    ]

    rows = workbench_ui.tool_trace_rows(audit)

    assert rows[0]["elapsed"] == "耗时未知"
    assert rows[0]["attempt"] is None
    assert rows[0]["code_label"] == "其他状态码"
    assert rows[0]["match_reason"] == "调用记录缺少证据标识"
    assert rows[1]["elapsed"] == "0.00 ms"
    assert rows[1]["attempt"] is None
    assert rows[1]["status"] == "失败"
    assert rows[2]["status"] == "未知状态"
    assert rows[2]["elapsed"] == "耗时未知"
    assert rows[2]["summary"] == "状态未知"
    assert rows[3]["tool"] == "未知工具"
    assert rows[3]["status"] == "未知状态"
    assert HIDDEN_SENSITIVE_CODE not in str(rows)


def test_tool_trace_rows_strict_reused_flag_and_elapsed_degradation():
    audit = [
        {
            "call_id": HIDDEN_CALL,
            "tool": "sales_summary",
            "status": "ok",
            "code": "ok",
            "elapsed_ms": 12.5,
            "evidence_id": "ev-sales",
            "reused": True,
            "execution_key": HIDDEN_KEY,
        },
        {
            "tool": "sales_summary",
            "status": "ok",
            "code": "ok",
            "elapsed_ms": 3.0,
            "reused": "false",
        },
        {
            "tool": "sales_summary",
            "status": "ok",
            "code": "ok",
            "elapsed_ms": 4.0,
            "reused": "true",
        },
        {
            "tool": "sales_summary",
            "status": "ok",
            "code": "ok",
            "elapsed_ms": 5.0,
            "reused": 1,
        },
        {
            "tool": "inventory_status",
            "status": "failed",
            "code": "inventory_timeout",
            "elapsed_ms": 300.0,
            "reused": True,
        },
        {
            "tool": "warehouse_policy",
            "status": "rejected",
            "code": "already_obtained",
            "elapsed_ms": 0.5,
            "reused": True,
        },
        {"tool": "sales_summary", "status": "ok", "code": "ok", "elapsed_ms": -1.0},
        {"tool": "sales_summary", "status": "ok", "code": "ok", "elapsed_ms": float("nan")},
        {"tool": "sales_summary", "status": "ok", "code": "ok", "elapsed_ms": float("inf")},
        {"tool": "sales_summary", "status": "ok", "code": "ok", "elapsed_ms": "not-a-number"},
        {"tool": "sales_summary", "status": "ok", "code": "ok", "elapsed_ms": True},
        {"tool": "sales_summary", "status": "ok", "code": "ok", "elapsed_ms": "3.5"},
        {"tool": "sales_summary", "status": "ok", "code": "ok", "reused": True},
    ]

    rows = workbench_ui.tool_trace_rows(audit, _evidence(), _sections())

    assert [row["reused"] for row in rows[:6]] == [True, False, False, False, False, False]
    assert [row["reused"] for row in rows[6:]] == [False] * 6 + [True]
    assert rows[0]["summary"] == "已复用保存结果并纳入报告"
    assert rows[1]["summary"] == "调用成功，但未能确认采纳（调用记录缺少证据标识）"
    assert rows[2]["summary"] == "调用成功，但未能确认采纳（调用记录缺少证据标识）"
    assert rows[3]["summary"] == "调用成功，但未能确认采纳（调用记录缺少证据标识）"
    assert rows[4]["summary"] == "库存服务超时，未取得有效结果"
    assert rows[5]["summary"] == "该依据已取得，未重复运行"
    assert [row["elapsed"] for row in rows[6:11]] == ["耗时未知"] * 5
    assert rows[11]["elapsed"] == "3.50 ms"
    assert rows[12]["elapsed"] == "耗时未知"

    serialized = str(rows)
    for hidden in (HIDDEN_KEY, HIDDEN_CALL, "ev-sales"):
        assert hidden not in serialized
    assert all(
        "call_id" not in row and "execution_key" not in row and "evidence_id" not in row
        for row in rows
    )


def test_tool_trace_rows_do_not_match_duplicate_conflicting_or_dangling_evidence():
    evidence = _evidence() + [
        {"source_type": "sql", "evidence_id": "ev-sales", "snapshot": "dup", "data": {}},
        {"source_type": "document", "evidence_id": "ev-orphan", "document": {}},
    ]
    sections = [{"title": "销售汇总", "text": "x", "evidence_id": "ev-sales"}]
    audit = [
        {"tool": "sales_summary", "status": "ok", "code": "ok", "elapsed_ms": 1.0, "evidence_id": "ev-sales"},
        {"tool": "sales_summary", "status": "ok", "code": "ok", "elapsed_ms": 1.0, "evidence_id": "ev-stock"},
        {"tool": "sales_summary", "status": "ok", "code": "ok", "elapsed_ms": 1.0, "evidence_id": "ev-missing"},
        {"tool": "warehouse_policy", "status": "ok", "code": "ok", "elapsed_ms": 1.0, "evidence_id": "ev-orphan"},
        {"tool": "sales_summary", "status": "ok", "code": "ok", "elapsed_ms": 1.0},
    ]

    rows = workbench_ui.tool_trace_rows(audit, evidence, sections)

    assert rows[0]["match_reason"] == "报告依据标识重复，无法唯一匹配"
    assert rows[1]["match_reason"] == "依据来源类型与工具不匹配"
    assert rows[2]["match_reason"] == "报告依据中找不到对应记录"
    assert rows[3]["match_reason"] == "报告章节未引用该依据"
    assert rows[4]["match_reason"] == "调用记录缺少证据标识"
    assert all(row["evidence"] is None for row in rows)


def test_tool_trace_rows_mark_ambiguous_success_links_unmatched():
    audit = [
        {"tool": "inventory_status", "status": "ok", "code": "ok", "elapsed_ms": 1.0, "evidence_id": "ev-stock"},
        {"tool": "inventory_status", "status": "ok", "code": "ok", "elapsed_ms": 1.0, "evidence_id": "ev-stock"},
    ]

    rows = workbench_ui.tool_trace_rows(audit, _evidence(), _sections())

    assert [row["match_reason"] for row in rows] == [
        "多次成功调用关联同一依据，无法唯一匹配",
        "多次成功调用关联同一依据，无法唯一匹配",
    ]


def test_apptest_call_selection_shows_evidence_and_no_duplicate_requests(monkeypatch):
    fake = FakeWorkbenchAPI(threads_enabled=False)
    app = _open_app(monkeypatch, fake)
    app.text_input[0].input(ANALYST_TOKEN).run()
    next(button for button in app.button if button.label == "生成报告").click().run()

    assert not app.exception
    assert not app.error
    assert fake.requests.count(("POST", "/agent/tasks")) == 1
    assert "工具调用链" in [item.value for item in app.subheader]
    markdown = [item.value for item in app.markdown]
    assert "**1. 销售汇总** · 成功 · 12.50 ms" in markdown
    assert "**2. 库存快照** · 失败 · 300.00 ms" in markdown
    assert "**3. 库存快照** · 成功 · 25.00 ms" in markdown
    assert "**4. 仓库制度** · 已拒绝 · 0.50 ms" in markdown
    captions = [item.value for item in app.caption]
    assert "共 4 条审计记录 · 成功 2 · 拒绝 1 · 失败 1 · 其中已确认复用 0 条" in captions
    assert "结果摘要：销售汇总结果已纳入报告" in captions
    assert "结果摘要：库存服务超时，未取得有效结果" in captions
    assert "结果摘要：库存快照结果已纳入报告" in captions
    assert "结果摘要：该依据已取得，未重复运行" in captions
    details = [expander for expander in app.expander if expander.label == "调用细节"]
    assert len(details) == 4
    assert all(expander.proto.expanded is False for expander in details)
    assert "第 1 次尝试 · 状态码 正常" in [caption.value for caption in details[0].caption]
    assert "报告采纳：已纳入报告" in [caption.value for caption in details[0].caption]
    assert "报告采纳：未纳入（该次调用未成功，不参与报告采纳）" in [caption.value for caption in details[1].caption]

    rendered = _rendered_text(app)
    assert "对应依据：PostgreSQL 销售汇总" in rendered
    assert "ev-sales" not in rendered

    _select_call(app, 1)
    assert not app.exception
    assert not app.error
    rendered = _rendered_text(app)
    assert "未匹配到报告依据：该次调用未成功，不参与报告采纳" in rendered
    assert "对应依据：库存 HTTP API" not in rendered
    assert fake.requests.count(("POST", "/agent/tasks")) == 1

    _select_call(app, 2)
    assert not app.exception
    assert not app.error
    rendered = _rendered_text(app)
    assert "对应依据：库存 HTTP API" in rendered
    assert "数据快照 demo-snapshot" in rendered
    assert "A100" in rendered
    assert "ev-stock" not in rendered
    assert fake.requests.count(("POST", "/agent/tasks")) == 1

    app.run()
    assert not app.exception
    assert not app.error
    assert fake.requests.count(("POST", "/agent/tasks")) == 1
    rendered = _rendered_text(app)
    assert "对应依据：库存 HTTP API" in rendered
    for hidden in (
        HIDDEN_KEY,
        HIDDEN_CALL,
        "ev-sales",
        "ev-stock",
        "ev-policy",
        ANALYST_TOKEN,
        sha256(ANALYST_TOKEN.encode()).hexdigest(),
    ):
        assert hidden not in rendered


def test_apptest_unmatched_reasons_and_duplicate_evidence_display(monkeypatch):
    evidence = _evidence() + [
        {"source_type": "document", "evidence_id": "ev-dup", "snapshot": "dup", "document": {}},
        {"source_type": "document", "evidence_id": "ev-dup", "snapshot": "dup", "document": {}},
        {"source_type": "document", "evidence_id": "ev-orphan", "snapshot": "orphan", "document": {}},
    ]
    sections = _sections() + [
        {"title": "重复依据章节", "text": "合成重复依据。", "evidence_id": "ev-dup"},
    ]
    audit = [
        {"tool": "sales_summary", "status": "ok", "code": "ok", "elapsed_ms": 1.0},
        {"tool": "sales_summary", "status": "ok", "code": "ok", "elapsed_ms": 1.0, "evidence_id": "ev-stock"},
        {"tool": "warehouse_policy", "status": "ok", "code": "ok", "elapsed_ms": 1.0, "evidence_id": "ev-dup"},
        {"tool": "sales_summary", "status": "ok", "code": "ok", "elapsed_ms": 1.0, "evidence_id": "ev-dangling"},
        {"tool": "warehouse_policy", "status": "ok", "code": "ok", "elapsed_ms": 1.0, "evidence_id": "ev-orphan"},
        {"tool": "sales_summary", "status": "ok", "code": "ok", "elapsed_ms": 1.0, "evidence_id": "ev-sales"},
        {"tool": "sales_summary", "status": "ok", "code": "ok", "elapsed_ms": 1.0, "evidence_id": "ev-sales"},
    ]
    fake = FakeWorkbenchAPI(
        threads_enabled=False,
        next_report=_report(
            task_id="report-unmatched",
            audit=audit,
            evidence=evidence,
            sections=sections,
        ),
    )
    app = _open_app(monkeypatch, fake)
    app.text_input[0].input(ANALYST_TOKEN).run()
    next(button for button in app.button if button.label == "生成报告").click().run()

    assert not app.exception
    assert not app.error
    assert any("报告包含重复证据标识，未自动覆盖。" in item.value for item in app.warning)
    labels = [expander.label for expander in app.expander]
    assert "仓库制度原文 · 重复记录 1" in labels
    assert "仓库制度原文 · 重复记录 2" in labels

    reasons = [
        "调用记录缺少证据标识",
        "依据来源类型与工具不匹配",
        "报告依据标识重复，无法唯一匹配",
        "报告依据中找不到对应记录",
        "报告章节未引用该依据",
        "多次成功调用关联同一依据，无法唯一匹配",
        "多次成功调用关联同一依据，无法唯一匹配",
    ]
    for index, reason in enumerate(reasons):
        _select_call(app, index)
        assert not app.exception
        assert not app.error
        assert f"未匹配到报告依据：{reason}" in _rendered_text(app)
    assert "ev-dangling" not in _rendered_text(app)


def test_apptest_timeout_then_success_and_permanent_failure_partial_report(monkeypatch):
    report = _report(
        task_id="report-partial",
        status="partial",
        stop_reason="missing_evidence",
        sections=[{"title": "销售汇总", "text": "合成销售额 ¥1,450.00", "evidence_id": "ev-sales"}],
        evidence=[_evidence()[0]],
        missing_tools=["inventory_status", "warehouse_policy"],
        audit=[
            {
                "call_id": "c1",
                "tool": "inventory_status",
                "status": "failed",
                "code": "inventory_timeout",
                "elapsed_ms": 300.0,
                "attempt": 1,
            },
            {
                "call_id": "c2",
                "tool": "inventory_status",
                "status": "failed",
                "code": "inventory_unavailable",
                "elapsed_ms": 250.0,
                "attempt": 2,
            },
            {
                "call_id": "c3",
                "tool": "sales_summary",
                "status": "ok",
                "code": "ok",
                "elapsed_ms": 12.5,
                "attempt": 1,
                "evidence_id": "ev-sales",
            },
            {
                "call_id": "c4",
                "tool": "warehouse_policy",
                "status": "rejected",
                "code": "permission_denied",
                "elapsed_ms": 0.5,
                "attempt": 1,
            },
        ],
    )
    fake = FakeWorkbenchAPI(threads_enabled=False, next_report=report)
    app = _open_app(monkeypatch, fake)
    app.text_input[0].input(ANALYST_TOKEN).run()
    next(button for button in app.button if button.label == "生成报告").click().run()

    assert not app.exception
    assert not app.error
    assert any(
        "已取得部分结果" in item.value and "部分工具未能提供可核查的证据" in item.value
        for item in app.warning
    )
    assert "合成销售额 ¥1,450.00" in [item.value for item in app.text]
    captions = [item.value for item in app.caption]
    assert "缺少依据：库存快照、仓库制度" in captions
    assert "结果摘要：库存服务超时，未取得有效结果" in captions
    assert "结果摘要：库存服务暂不可用，未取得有效结果" in captions
    assert "结果摘要：销售汇总结果已纳入报告" in captions
    assert "结果摘要：当前角色无权执行，未运行该工具" in captions

    _select_call(app, 0)
    assert "未匹配到报告依据：该次调用未成功，不参与报告采纳" in _rendered_text(app)
    _select_call(app, 2)
    assert "对应依据：PostgreSQL 销售汇总" in _rendered_text(app)
    assert "ev-sales" not in _rendered_text(app)

    rows = workbench_ui.tool_trace_rows(report["audit"], report["evidence"], report["sections"])
    assert rows[0]["evidence"] is None and rows[1]["evidence"] is None
    assert rows[2]["evidence"] is not None
    assert rows[3]["evidence"] is None


def test_apptest_rejected_reused_and_unknown_codes_are_redacted(monkeypatch):
    report = _report(
        task_id="report-reused",
        audit=[
            {
                "call_id": HIDDEN_CALL,
                "tool": "sales_summary",
                "status": "ok",
                "code": "ok",
                "elapsed_ms": 7.5,
                "attempt": 2,
                "evidence_id": "ev-sales",
                "reused": True,
                "execution_key": HIDDEN_KEY,
            },
            {
                "tool": "inventory_status",
                "status": "rejected",
                "code": "invalid_arguments",
                "elapsed_ms": 0.5,
                "attempt": 1,
            },
            {
                "tool": "warehouse_policy",
                "status": "failed",
                "code": HIDDEN_SENSITIVE_CODE,
                "elapsed_ms": 1.0,
                "attempt": 1,
            },
            {
                "tool": "sales_summary",
                "status": "ok",
                "code": "ok",
                "elapsed_ms": 2.0,
                "attempt": 1,
                "reused": "false",
            },
            {
                "tool": "inventory_status",
                "status": "failed",
                "code": "inventory_timeout",
                "elapsed_ms": 250.0,
                "attempt": 2,
                "reused": True,
            },
            {
                "tool": "warehouse_policy",
                "status": "rejected",
                "code": "already_obtained",
                "elapsed_ms": 0.5,
                "attempt": 1,
                "reused": True,
            },
        ],
    )
    fake = FakeWorkbenchAPI(threads_enabled=False, next_report=report)
    app = _open_app(monkeypatch, fake)
    app.text_input[0].input(ANALYST_TOKEN).run()
    next(button for button in app.button if button.label == "生成报告").click().run()

    assert not app.exception
    assert not app.error
    captions = [item.value for item in app.caption]
    assert "共 6 条审计记录 · 成功 2 · 拒绝 2 · 失败 2 · 其中已确认复用 1 条" in captions
    assert "结果摘要：已复用保存结果并纳入报告" in captions
    assert "结果摘要：参数不符合任务范围，未运行该工具" in captions
    assert "结果摘要：执行失败，未取得有效结果" in captions
    markdown = [item.value for item in app.markdown]
    assert "**1. 销售汇总** · 成功 · 已复用 · 原记录耗时 7.50 ms" in markdown
    assert "**4. 销售汇总** · 成功 · 2.00 ms" in markdown
    assert "**5. 库存快照** · 失败 · 250.00 ms" in markdown
    assert "**6. 仓库制度** · 已拒绝 · 0.50 ms" in markdown
    assert sum("已复用 · 原记录耗时" in line for line in markdown) == 1
    detail_captions = [
        caption.value
        for expander in app.expander if expander.label == "调用细节"
        for caption in expander.caption
    ]
    assert "第 2 次尝试 · 状态码 正常 · 已复用保存结果 · 原记录耗时 7.50 ms" in detail_captions
    assert sum("已复用保存结果" in text for text in detail_captions) == 1
    assert "第 1 次尝试 · 状态码 其他状态码" in detail_captions
    rendered = _rendered_text(app)
    for hidden in (HIDDEN_KEY, HIDDEN_CALL, HIDDEN_SENSITIVE_CODE, "ev-sales"):
        assert hidden not in rendered


def test_apptest_legacy_report_missing_fields_and_dangling_references(monkeypatch):
    legacy = {
        "status": "completed",
        "sections": [
            {"title": "旧章节", "text": "旧报告正文", "evidence_id": "ev-old"},
            {"title": "缺依据标识章节", "text": "缺标识"},
            {"title": "悬空引用章节", "text": "悬空", "evidence_id": "ev-missing"},
            {"title": "重复证据章节", "text": "重复", "evidence_id": "ev-dup"},
        ],
        "evidence": [
            {"evidence_id": "ev-old", "source_type": "sql", "data": {"revenue_cents": 145000}},
            {"evidence_id": "ev-dup", "source_type": "sql", "data": {"value": 1}},
            {"evidence_id": "ev-dup", "source_type": "sql", "data": {"value": 2}},
        ],
        "audit": [
            {
                "call_id": HIDDEN_CALL,
                "tool": "sales_summary",
                "status": "ok",
                "code": HIDDEN_SENSITIVE_CODE,
                "evidence_id": "ev-old",
                "execution_key": HIDDEN_KEY,
            },
            {"tool": "unknown_tool", "status": "ok", "code": "ok", "evidence_id": "ev-old"},
            {"tool": "sales_summary", "status": "failed", "code": HIDDEN_SENSITIVE_CODE},
            {"call_id": "call-empty"},
            {
                "tool": "sales_summary",
                "status": "ok",
                "code": "ok",
                "elapsed_ms": -5.0,
                "reused": "false",
            },
            {"tool": "sales_summary", "status": "ok", "code": "ok", "elapsed_ms": "nan"},
            {
                "tool": "sales_summary",
                "status": "ok",
                "code": "ok",
                "elapsed_ms": "inf",
                "reused": True,
            },
            {
                "tool": "sales_summary",
                "status": "failed",
                "code": "sql_timeout",
                "elapsed_ms": "oops",
                "reused": True,
            },
        ],
    }
    fake = FakeWorkbenchAPI(threads_enabled=False, next_report=legacy)
    app = _open_app(monkeypatch, fake)
    app.text_input[0].input(ANALYST_TOKEN).run()
    next(button for button in app.button if button.label == "生成报告").click().run()

    assert not app.exception
    assert not app.error
    assert "旧报告正文" in [item.value for item in app.text]
    captions = [item.value for item in app.caption]
    assert "未关联依据" in captions
    assert "未找到对应依据" in captions
    assert any("报告包含重复证据标识，未自动覆盖。" in item.value for item in app.warning)
    labels = [expander.label for expander in app.expander]
    assert "PostgreSQL 销售汇总 · 重复记录 1" in labels
    assert "PostgreSQL 销售汇总 · 重复记录 2" in labels
    assert "任务 ID 未知任务 · 耗时未知" in captions
    assert "模型调用 未知 次 · 输入 未知 Token · 输出 未知 Token" in captions
    assert "超出预算的提议：未知" in captions
    assert "共 8 条审计记录 · 成功 5 · 拒绝 0 · 失败 2 · 未知 1 · 其中已确认复用 1 条" in captions
    assert "**4. 未知工具** · 未知状态 · 耗时未知" in [item.value for item in app.markdown]
    markdown = [item.value for item in app.markdown]
    assert "**7. 销售汇总** · 成功 · 已复用 · 原记录耗时未知" in markdown
    assert "**8. 销售汇总** · 失败 · 耗时未知" in markdown
    assert sum("已复用" in line for line in markdown) == 1

    rendered = _rendered_text(app)
    assert "耗时未知" in rendered
    assert "尝试次数未知" in rendered
    assert "状态码 其他状态码" in rendered
    assert "0.00 ms" not in rendered
    assert "nan ms" not in rendered
    assert "inf ms" not in rendered
    assert "-5.00 ms" not in rendered
    for hidden in (HIDDEN_KEY, HIDDEN_CALL, HIDDEN_SENSITIVE_CODE, "ev-old", "ev-dup", "ev-missing"):
        assert hidden not in rendered

    _select_call(app, 0)
    rendered = _rendered_text(app)
    assert "对应依据：PostgreSQL 销售汇总" in rendered
    assert "ev-old" not in rendered


def test_apptest_missing_audit_is_reported_as_unknown(monkeypatch):
    report = _report(task_id="report-no-audit", audit=None)
    fake = FakeWorkbenchAPI(threads_enabled=False, next_report=report)
    app = _open_app(monkeypatch, fake)
    app.text_input[0].input(ANALYST_TOKEN).run()
    next(button for button in app.button if button.label == "生成报告").click().run()

    assert not app.exception
    assert not app.error
    assert "未提供工具调用记录。" in [item.value for item in app.caption]


def test_apptest_threaded_rerun_history_and_thread_switch_reset_selection(monkeypatch):
    thread_b_report = _report(
        task_id="run-b",
        audit=[{
            "call_id": "call-b",
            "tool": "sales_summary",
            "status": "ok",
            "code": "ok",
            "elapsed_ms": 9.0,
            "attempt": 1,
            "evidence_id": "ev-sales",
            "reused": True,
        }],
    )
    runs = {
        "thread-demo": [{
            "run_id": "run-old",
            "task": {"kind": "overview"},
            "report": _report(
                task_id="run-old",
                audit=[{
                    "call_id": "call-old",
                    "tool": "sales_summary",
                    "status": "ok",
                    "code": "ok",
                    "elapsed_ms": 10.0,
                    "attempt": 1,
                    "evidence_id": "ev-sales",
                    "reused": True,
                }],
            ),
        }],
        "thread-two": [{
            "run_id": "run-b",
            "task": {"kind": "overview"},
            "report": thread_b_report,
        }],
    }
    fake = FakeWorkbenchAPI(threads_enabled=True, runs=runs)
    app = _open_app(monkeypatch, fake)
    app.text_input[0].input(ANALYST_TOKEN).run()

    assert not app.exception
    assert not app.error
    assert [item.value for item in app.markdown if item.value.startswith("**1. ")] == [
        "**1. 销售汇总** · 成功 · 已复用 · 原记录耗时 10.00 ms"
    ]
    assert "共 1 条审计记录 · 成功 1 · 拒绝 0 · 失败 0 · 其中已确认复用 1 条" in [
        item.value for item in app.caption
    ]

    next(button for button in app.button if button.label == "生成报告").click().run()
    assert not app.exception
    assert not app.error
    assert not any(method == "POST" and path == "/agent/tasks" for method, path in fake.requests)
    runs_box = next(box for box in app.selectbox if box.label == "会话记录")
    new_run = runs_box.value
    assert new_run != "run-old"
    assert fake.requests.count(("PUT", f"/agent/threads/thread-demo/runs/{new_run}")) == 1

    _select_call(app, 3)
    assert "未匹配到报告依据：该次调用未成功，不参与报告采纳" in _rendered_text(app)

    next(box for box in app.selectbox if box.label == "会话记录").select("run-old").run()
    assert not app.exception
    assert not app.error
    rendered = _rendered_text(app)
    assert "对应依据：PostgreSQL 销售汇总" in rendered
    assert "未匹配到报告依据" not in rendered
    assert "**1. 销售汇总** · 成功 · 已复用 · 原记录耗时 10.00 ms" in [
        item.value for item in app.markdown
    ]

    next(box for box in app.selectbox if box.label == "会话记录").select(new_run).run()
    assert not app.exception
    assert not app.error
    rendered = _rendered_text(app)
    assert "对应依据：PostgreSQL 销售汇总" in rendered
    assert "未匹配到报告依据" not in rendered
    assert "共 4 条审计记录 · 成功 2 · 拒绝 1 · 失败 1 · 其中已确认复用 0 条" in [
        item.value for item in app.caption
    ]

    next(box for box in app.selectbox if box.label == "当前会话").select("thread-two").run()
    assert not app.exception
    assert not app.error
    rendered = _rendered_text(app)
    assert "对应依据：PostgreSQL 销售汇总" in rendered
    assert "未匹配到报告依据" not in rendered
    assert "**1. 销售汇总** · 成功 · 已复用 · 原记录耗时 9.00 ms" in [
        item.value for item in app.markdown
    ]
    assert "共 1 条审计记录 · 成功 1 · 拒绝 0 · 失败 0 · 其中已确认复用 1 条" in [
        item.value for item in app.caption
    ]

    next(box for box in app.selectbox if box.label == "当前会话").select("thread-demo").run()
    assert not app.exception
    assert not app.error
    rendered = _rendered_text(app)
    assert "对应依据：PostgreSQL 销售汇总" in rendered
    assert "未匹配到报告依据" not in rendered
    assert fake.requests.count(("PUT", f"/agent/threads/thread-demo/runs/{new_run}")) == 1
    assert not any(method == "POST" and path == "/agent/tasks" for method, path in fake.requests)


def test_apptest_resume_reuse_trace_summary_and_original_elapsed(harness, monkeypatch):
    interruption = _arm_interruption(monkeypatch, "sales_summary")
    app = harness.open_app()
    _login_overview(app, OVERVIEW_QUESTION)
    _click(app, "生成报告")
    assert not app.exception
    puts = harness.requests("PUT")
    assert len(puts) == 1 and puts[0]["status"] == 500
    thread_id = puts[0]["path"].split("/")[3]
    run_id = puts[0]["path"].split("/")[5]
    assert interruption == {"armed": False, "fired": 1, "tool": "sales_summary"}
    original_audit = next(
        row["audit"] for row in harness.store.attempt_rows if row["tool"] == "sales_summary"
    )
    original_elapsed = original_audit["elapsed_ms"]
    original_elapsed_text = f"{float(original_elapsed):.2f} ms"

    app.run()
    app.run()
    assert not app.exception
    assert not app.error
    _click(app, "继续任务")
    assert not app.exception
    assert not app.error
    report = _run_row(harness, thread_id, run_id)["report"]
    assert report["reused_results"] == 1
    assert [step["reused"] for step in report["audit"]] == [True, False, False]
    assert [step["attempt"] for step in report["audit"]] == [1, 1, 1]
    assert report["audit"][0]["elapsed_ms"] == original_elapsed

    markdown = [item.value for item in app.markdown]
    tool_lines = [line for line in markdown if line.startswith(("**1. ", "**2. ", "**3. "))]
    assert len(tool_lines) == 3
    assert tool_lines[0] == (
        f"**1. 销售汇总** · 成功 · 已复用 · 原记录耗时 {original_elapsed_text}"
    )
    assert tool_lines[1].startswith("**2. 库存快照** · 成功 · ")
    assert tool_lines[2].startswith("**3. 仓库制度** · 成功 · ")
    assert sum("已复用" in line for line in tool_lines) == 1

    captions = [item.value for item in app.caption]
    assert "共 3 条审计记录 · 成功 3 · 拒绝 0 · 失败 0 · 其中已确认复用 1 条" in captions
    assert "重试 0 次 · 恢复时复用结果 1 条" in captions
    steps = report["agent_steps"]
    assert [step["name"] for step in steps] == [
        "supervisor", "data_agent", "knowledge_agent", "report_agent"
    ]
    step_roles = ("主管", "数据", "知识", "报告")
    expected_steps = [
        f"Agent 步骤 {index} · {role} · {step['elapsed_ms']:.2f} ms"
        for index, (step, role) in enumerate(zip(steps, step_roles), start=1)
    ]
    assert [text for text in captions if text.startswith("Agent 步骤 ")] == expected_steps
    assert "Agent 角色路径：主管 → 数据 → 知识 → 报告" in captions
    assert any("含恢复前历史" in text for text in captions)
    detail_captions = [
        caption.value
        for expander in app.expander if expander.label == "调用细节"
        for caption in expander.caption
    ]
    assert (
        f"第 1 次尝试 · 状态码 正常 · 已复用保存结果 · 原记录耗时 {original_elapsed_text}"
        in detail_captions
    )
    assert sum("已复用保存结果" in text for text in detail_captions) == 1
    trace_text = "\n".join(tool_lines + captions + detail_captions)
    for forbidden in ("本轮新增", "节省", "端到端"):
        assert forbidden not in trace_text

    _select_call(app, 0)
    rendered = _rendered_text(app)
    assert "对应报告章节：第 1 节 · 销售汇总" in rendered
    assert "对应依据：PostgreSQL 销售汇总" in rendered
    _click(app, "定位对应章节")
    assert not app.exception
    assert not app.error
    assert "▶ 当前定位章节" in _rendered_text(app)

    before_requests = (len(harness.requests("PUT")), len(harness.requests("POST")))
    app.run()
    assert not app.exception
    assert not app.error
    assert (len(harness.requests("PUT")), len(harness.requests("POST"))) == before_requests

    rendered = _rendered_text(app)
    hidden_values = {
        str(step[key]) for step in report["audit"] for key in ("call_id", "execution_key")
        if step.get(key)
    } | {
        str(item["evidence_id"]) for item in report["evidence"] if item.get("evidence_id")
    }
    assert hidden_values
    for hidden in hidden_values:
        assert hidden not in rendered
    assert ANALYST_TOKEN not in rendered


def test_apptest_timeout_retry_with_recovery_fixture_shows_no_reuse(harness, monkeypatch):
    from enterprise_rag.apps.enterprise_agent.contracts import inventory_status
    from enterprise_rag.apps.enterprise_agent.tools import ToolFailure

    original_execute = harness.tools.execute
    state = {"failed": False}

    def flaky_execute(params):
        if isinstance(params, inventory_status) and not state["failed"]:
            state["failed"] = True
            raise ToolFailure("inventory_timeout")
        return original_execute(params)

    monkeypatch.setattr(harness.tools, "execute", flaky_execute)
    app = harness.open_app()
    _login_overview(app, OVERVIEW_QUESTION)
    _click(app, "生成报告")
    assert not app.exception
    assert not app.error
    assert state["failed"] is True

    captions = [item.value for item in app.caption]
    assert "共 4 条审计记录 · 成功 3 · 拒绝 0 · 失败 1 · 其中已确认复用 0 条" in captions
    assert "重试 1 次 · 恢复时复用结果 0 条" in captions
    markdown = [item.value for item in app.markdown]
    assert any(line.startswith("**2. 库存快照** · 失败 · ") for line in markdown)
    assert any(line.startswith("**3. 库存快照** · 成功 · ") for line in markdown)
    assert not any("已复用" in line for line in markdown)
    detail_captions = [
        caption.value
        for expander in app.expander if expander.label == "调用细节"
        for caption in expander.caption
    ]
    assert any("第 1 次尝试 · 状态码 库存查询超时" in text for text in detail_captions)
    assert any("第 2 次尝试 · 状态码 正常" in text for text in detail_captions)
    assert not any("已复用保存结果" in text for text in detail_captions)

    _select_call(app, 2)
    rendered = _rendered_text(app)
    assert "对应报告章节：第 2 节 · 库存快照" in rendered
    assert "对应依据：库存 HTTP API" in rendered
    assert "已复用" not in rendered


def test_apptest_permission_change_and_forbidden_role_regression(monkeypatch):
    fake = FakeWorkbenchAPI(threads_enabled=False)
    app = _open_app(monkeypatch, fake)
    app.text_input[0].input(ANALYST_TOKEN).run()
    next(button for button in app.button if button.label == "生成报告").click().run()
    assert not app.exception
    assert any("销售汇总" in item.value for item in app.markdown)

    app.text_input[0].input(VIEWER_TOKEN).run()
    assert not app.exception
    assert not app.error
    assert app.selectbox[0].options == ["仓库制度"]
    assert not any("销售汇总" in item.value for item in app.markdown)

    next(button for button in app.button if button.label == "生成报告").click().run()
    assert not app.exception
    assert not app.error
    assert "**1. 权限校验** · 已拒绝 · 0.00 ms" in [item.value for item in app.markdown]
    assert "结果摘要：当前角色无权执行，未运行该工具" in [item.value for item in app.caption]
    assert any("当前角色无权执行" in item.value for item in app.warning)
    rendered = _rendered_text(app)
    assert ANALYST_TOKEN not in rendered
    assert VIEWER_TOKEN not in rendered
    assert sha256(VIEWER_TOKEN.encode()).hexdigest() not in rendered

    app.text_input[0].input(FORBIDDEN_TOKEN).run()
    assert not app.exception
    assert any("当前角色无权执行此操作。" in item.value for item in app.error)
    assert not any("工具调用链" == item.value for item in app.subheader)
    assert FORBIDDEN_TOKEN not in _rendered_text(app)


def test_apptest_empty_audit_still_renders_chain_placeholder(monkeypatch):
    fake = FakeWorkbenchAPI(threads_enabled=False, next_report=_report(task_id="report-empty", audit=[]))
    app = _open_app(monkeypatch, fake)
    app.text_input[0].input(ANALYST_TOKEN).run()
    next(button for button in app.button if button.label == "生成报告").click().run()

    assert not app.exception
    assert "工具调用链" in [item.value for item in app.subheader]
    assert "本次任务没有工具调用记录。" in [item.value for item in app.caption]
    assert app.markdown == []


def test_apptest_real_inprocess_report_steps_match_order_and_duration(harness):
    app = harness.open_app()
    _login_overview(app, OVERVIEW_QUESTION)
    _click(app, "生成报告")
    assert not app.exception
    assert not app.error

    puts = harness.requests("PUT")
    assert len(puts) == 1 and puts[0]["status"] == 200
    thread_id = puts[0]["path"].split("/")[3]
    run_id = puts[0]["path"].split("/")[5]
    report = _run_row(harness, thread_id, run_id)["report"]
    steps = report["agent_steps"]
    assert [step["name"] for step in steps] == [
        "supervisor", "data_agent", "knowledge_agent", "report_agent"
    ]
    assert all(step["elapsed_ms"] >= 0 for step in steps)

    roles = {"supervisor": "主管", "data_agent": "数据", "knowledge_agent": "知识", "report_agent": "报告"}
    expected_steps = [
        f"Agent 步骤 {index} · {roles[step['name']]} · {step['elapsed_ms']:.2f} ms"
        for index, step in enumerate(steps, start=1)
    ]
    captions = [item.value for item in app.caption]
    assert [text for text in captions if text.startswith("Agent 步骤 ")] == expected_steps
    assert "Agent 角色路径：主管 → 数据 → 知识 → 报告" in captions
    assert any("步骤记录耗时不等同工具审计、模型调用或任务总时长" in text for text in captions)
    assert "共 3 条审计记录 · 成功 3 · 拒绝 0 · 失败 0 · 其中已确认复用 0 条" in captions
    assert "重试 0 次 · 恢复时复用结果 0 条" in captions

    _select_call(app, 0)
    rendered = _rendered_text(app)
    assert "对应报告章节：第 1 节 · 销售汇总" in rendered
    assert "对应依据：PostgreSQL 销售汇总" in rendered

    before = (len(harness.requests("PUT")), len(harness.requests("POST")))
    app.run()
    assert not app.exception
    assert not app.error
    assert (len(harness.requests("PUT")), len(harness.requests("POST"))) == before
    captions = [item.value for item in app.caption]
    assert [text for text in captions if text.startswith("Agent 步骤 ")] == expected_steps


def test_agent_step_helpers_whitelist_roles_and_degrade_invalid_elapsed():
    class RaisingFloat:
        def __float__(self):
            raise RuntimeError("synthetic float failure")

    class RaisingDict(dict):
        def get(self, key, default=None):
            raise RuntimeError("synthetic get failure")

    assert workbench_ui._agent_step_role({"name": "supervisor"}) == "主管"
    assert workbench_ui._agent_step_role({"name": "data_agent"}) == "数据"
    assert workbench_ui._agent_step_role({"name": "knowledge_agent"}) == "知识"
    assert workbench_ui._agent_step_role({"name": "report_agent"}) == "报告"
    for step in (
        {"name": ["supervisor"]},
        {"name": {"name": "supervisor"}},
        {"name": "unknown-role"},
        {"name": None},
        {"name": 7},
        "not-a-dict",
        None,
        RaisingDict(name="supervisor"),
    ):
        assert workbench_ui._agent_step_role(step) == "未知角色"

    for value in (
        None, True, False, -1, -0.01, float("nan"), float("inf"), float("-inf"),
        "not-a-number", [], {}, 10 ** 400, RaisingFloat(),
    ):
        assert workbench_ui._agent_step_elapsed({"elapsed_ms": value}) == "耗时未知"
    assert workbench_ui._agent_step_elapsed({"elapsed_ms": 12.5}) == "12.50 ms"
    assert workbench_ui._agent_step_elapsed({"elapsed_ms": 0}) == "0.00 ms"
    assert workbench_ui._agent_step_elapsed({"elapsed_ms": "7.25"}) == "7.25 ms"
    assert workbench_ui._agent_step_elapsed({"elapsed_ms": 1, "call_id": "hidden"}) == "1.00 ms"
    assert workbench_ui._agent_step_elapsed("not-a-dict") == "耗时未知"
    assert workbench_ui._agent_step_elapsed(None) == "耗时未知"
    assert workbench_ui._agent_step_elapsed(RaisingDict(elapsed_ms=1.0)) == "耗时未知"


def test_apptest_agent_steps_duplicate_and_malformed_entries_degrade(monkeypatch):
    steps = [
        {"name": "supervisor", "elapsed_ms": 12.5},
        {"name": "data_agent", "elapsed_ms": 30.0},
        {"name": "data_agent", "elapsed_ms": 7.25},
        {"name": ["data_agent"], "elapsed_ms": True},
        {"name": {"role": "report_agent"}, "elapsed_ms": -5},
        {"name": "secret_role_should_not_echo", "elapsed_ms": "not-a-number"},
        {"name": "report_agent"},
        "not-a-dict",
        {"name": "knowledge_agent", "elapsed_ms": 0.0, "call_id": "hidden-step-call",
         "execution_key": "hidden-step-key", "evidence_id": "hidden-step-evidence"},
    ]
    report = _report(task_id="report-malformed-steps", agent_steps=steps)
    fake = FakeWorkbenchAPI(threads_enabled=False, next_report=report)
    app = _open_app(monkeypatch, fake)
    app.text_input[0].input(ANALYST_TOKEN).run()
    next(button for button in app.button if button.label == "生成报告").click().run()

    assert not app.exception
    assert not app.error
    captions = [item.value for item in app.caption]
    assert [text for text in captions if text.startswith("Agent 步骤 ")] == [
        "Agent 步骤 1 · 主管 · 12.50 ms",
        "Agent 步骤 2 · 数据 · 30.00 ms",
        "Agent 步骤 3 · 数据 · 7.25 ms",
        "Agent 步骤 4 · 未知角色 · 耗时未知",
        "Agent 步骤 5 · 未知角色 · 耗时未知",
        "Agent 步骤 6 · 未知角色 · 耗时未知",
        "Agent 步骤 7 · 报告 · 耗时未知",
        "Agent 步骤 8 · 未知角色 · 耗时未知",
        "Agent 步骤 9 · 知识 · 0.00 ms",
    ]
    assert "Agent 角色路径：主管 → 数据 → 数据 → 未知角色 → 未知角色 → 未知角色 → 报告 → 未知角色 → 知识" in captions
    rendered = _rendered_text(app)
    for hidden in (
        "secret_role_should_not_echo",
        "hidden-step-call",
        "hidden-step-key",
        "hidden-step-evidence",
        "['data_agent']",
        "{'role': 'report_agent'}",
        "data_agent",
        "report_agent",
        "supervisor",
        "knowledge_agent",
    ):
        assert hidden not in rendered

    before = fake.requests.count(("POST", "/agent/tasks"))
    app.run()
    assert not app.exception
    assert not app.error
    assert fake.requests.count(("POST", "/agent/tasks")) == before == 1


def test_apptest_agent_steps_history_switch_and_legacy_reports(monkeypatch):
    legacy_report = _report(task_id="run-c")
    legacy_report.pop("agent_steps")
    runs = {
        "thread-demo": [{
            "run_id": "run-a",
            "task": {"kind": "overview"},
            "report": _report(
                task_id="run-a",
                agent_steps=[
                    {"name": "supervisor", "elapsed_ms": 12.5},
                    {"name": "data_agent", "elapsed_ms": 30.0},
                ],
            ),
        }],
        "thread-two": [{
            "run_id": "run-b",
            "task": {"kind": "overview"},
            "report": _report(
                task_id="run-b",
                status="partial",
                stop_reason="missing_evidence",
                agent_steps=[
                    {"name": "knowledge_agent", "elapsed_ms": 4.0},
                    {"name": "report_agent", "elapsed_ms": 5.5},
                ],
            ),
        }],
        "thread-legacy": [{
            "run_id": "run-c",
            "task": {"kind": "overview"},
            "report": legacy_report,
        }],
        "thread-empty": [{
            "run_id": "run-d",
            "task": {"kind": "overview"},
            "report": _report(task_id="run-d", agent_steps=[]),
        }],
        "thread-bad": [{
            "run_id": "run-e",
            "task": {"kind": "overview"},
            "report": _report(task_id="run-e", agent_steps="unexpected"),
        }],
    }
    fake = FakeWorkbenchAPI(threads_enabled=True, runs=runs)
    app = _open_app(monkeypatch, fake)
    app.text_input[0].input(ANALYST_TOKEN).run()
    assert not app.exception
    assert not app.error

    def step_lines():
        return [item.value for item in app.caption if item.value.startswith("Agent 步骤 ")]

    def captions():
        return [item.value for item in app.caption]

    assert step_lines() == [
        "Agent 步骤 1 · 主管 · 12.50 ms",
        "Agent 步骤 2 · 数据 · 30.00 ms",
    ]
    assert "Agent 角色路径：主管 → 数据" in captions()

    next(box for box in app.selectbox if box.label == "当前会话").select("thread-two").run()
    assert not app.exception
    assert not app.error
    assert step_lines() == [
        "Agent 步骤 1 · 知识 · 4.00 ms",
        "Agent 步骤 2 · 报告 · 5.50 ms",
    ]
    assert "Agent 角色路径：知识 → 报告" in captions()
    assert not any("主管" in text for text in step_lines())

    next(box for box in app.selectbox if box.label == "当前会话").select("thread-legacy").run()
    assert not app.exception
    assert not app.error
    assert not any(text.startswith("Agent 步骤") for text in captions())

    next(box for box in app.selectbox if box.label == "当前会话").select("thread-empty").run()
    assert not app.exception
    assert not app.error
    assert step_lines() == []
    assert "Agent 步骤：未记录" in captions()

    next(box for box in app.selectbox if box.label == "当前会话").select("thread-bad").run()
    assert not app.exception
    assert not app.error
    assert step_lines() == []
    assert "Agent 步骤：未知" in captions()

    assert not any(method == "POST" and path == "/agent/tasks" for method, path in fake.requests)
    assert not any(method == "PUT" for method, _ in fake.requests)
