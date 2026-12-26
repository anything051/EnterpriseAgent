"""Synthetic Streamlit workbench checks for the EA-037 tool call trace."""

from __future__ import annotations

from hashlib import sha256
from pathlib import Path

import httpx
import pytest

from enterprise_rag.apps.enterprise_agent import ui as workbench_ui

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "src/enterprise_rag/apps/enterprise_agent/ui.py"
ENDPOINT = "http://workbench-trace.test"
ANALYST_TOKEN = "analyst-demo-token"
VIEWER_TOKEN = "viewer-demo-token"
FORBIDDEN_TOKEN = "forbidden-demo-token"
HIDDEN_KEY = "do-not-display-key"
HIDDEN_CALL = "do-not-display-call"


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


def _report(*, task_id: str = "report-demo-one", audit: list[dict] | None = None,
            status: str = "completed", stop_reason: str = "done",
            sections: list[dict] | None = None, evidence: list[dict] | None = None,
            missing_tools: list[str] | None = None) -> dict:
    return {
        "task_id": task_id,
        "status": status,
        "stop_reason": stop_reason,
        "sections": sections if sections is not None else [
            {"title": "销售汇总", "text": "合成销售额 ¥1,450.00", "evidence_id": "ev-sales"},
            {"title": "库存快照", "text": "合成在库 24 件", "evidence_id": "ev-stock"},
            {"title": "仓库制度", "text": "合成制度要求 24 小时内登记差异。", "evidence_id": "ev-policy"},
        ],
        "evidence": evidence if evidence is not None else _evidence(),
        "missing_tools": missing_tools if missing_tools is not None else [],
        "audit": audit if audit is not None else [
            {
                "call_id": HIDDEN_CALL,
                "tool": "sales_summary",
                "status": "ok",
                "code": "ok",
                "elapsed_ms": 12.5,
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
                "reused": True,
            },
            {
                "call_id": "call-four",
                "tool": "warehouse_policy",
                "status": "rejected",
                "code": "already_obtained",
                "elapsed_ms": 0.5,
            },
        ],
        "model_calls": 2,
        "dropped_calls": 0,
        "elapsed_ms": 1500.0,
        "input_tokens": 10,
        "output_tokens": 20,
        "agent_steps": [],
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
        }],
    )


class FakeWorkbenchAPI:
    """In-memory stand-in for the EnterpriseAgent API used by the Streamlit UI."""

    def __init__(self, *, threads_enabled: bool = False):
        self.threads_enabled = threads_enabled
        self.runs = {
            "thread-demo": [{
                "run_id": "run-old",
                "task": {"kind": "overview"},
                "report": _report(
                    task_id="report-old",
                    audit=[{
                        "call_id": "call-old",
                        "tool": "sales_summary",
                        "status": "ok",
                        "code": "ok",
                        "elapsed_ms": 10.0,
                    }],
                ),
            }],
        }
        self.threads = {"thread-demo": {"thread_id": "thread-demo", "created_at": "2026-06-01T09:00:00"}}
        self.next_report = _report(task_id="report-new")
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
            return httpx.Response(200, json={"thread_id": "thread-demo"})
        if path == "/agent/threads/thread-demo/runs" and method == "GET":
            return httpx.Response(200, json=self.runs["thread-demo"])
        if path.startswith("/agent/threads/thread-demo/runs/") and method == "PUT":
            run_id = path.rsplit("/", 1)[-1]
            self.runs["thread-demo"].insert(0, {
                "run_id": run_id,
                "task": {"kind": "overview"},
                "report": self.next_report,
            })
            return httpx.Response(200, json={})
        if path == "/agent/tasks" and method == "POST":
            if role == "viewer":
                return httpx.Response(200, json=_denied_report())
            return httpx.Response(200, json=self.next_report)
        if path == "/agent/demo/policy":
            return httpx.Response(200, json={})
        if path.startswith("/agent/sources/"):
            return httpx.Response(200, json={"source_text": "合成制度原文"})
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


def test_tool_trace_rows_keep_order_and_only_expose_redacted_fields():
    audit = [
        {
            "call_id": HIDDEN_CALL,
            "tool": "sales_summary",
            "status": "ok",
            "code": "ok",
            "elapsed_ms": 12.5,
            "execution_key": HIDDEN_KEY,
        },
        {
            "call_id": "call-two",
            "tool": "warehouse_policy",
            "status": "rejected",
            "code": "already_obtained",
            "elapsed_ms": 0.5,
        },
        {
            "call_id": "call-three",
            "tool": "inventory_status",
            "status": "failed",
            "code": "inventory_timeout",
            "elapsed_ms": 300.0,
            "attempt": 2,
        },
        {
            "call_id": "call-four",
            "tool": "inventory_status",
            "status": "ok",
            "code": "ok",
            "elapsed_ms": 25.0,
            "reused": True,
        },
        {
            "call_id": "call-five",
            "tool": "custom_tool",
            "status": "unexpected",
            "code": "unexpected",
            "elapsed_ms": 0.0,
        },
    ]

    rows = workbench_ui.tool_trace_rows(audit)

    assert [row["order"] for row in rows] == [1, 2, 3, 4, 5]
    assert [row["tool"] for row in rows] == ["销售汇总", "仓库制度", "库存快照", "库存快照", "未知工具"]
    assert [row["status"] for row in rows] == ["成功", "已拒绝", "失败", "成功", "未知状态"]
    assert rows[0]["elapsed"] == "12.50 ms"
    assert rows[0]["summary"] == "销售汇总结果已写入报告"
    assert rows[1]["summary"] == "该依据已取得，未重复运行"
    assert rows[2]["summary"] == "库存服务超时，未取得有效结果"
    assert rows[2]["attempt"] == 2
    assert rows[3]["summary"] == "已复用本次任务保存的结果"
    assert rows[4]["summary"] == "状态未知"
    assert all("call_id" not in row and "execution_key" not in row for row in rows)
    assert HIDDEN_KEY not in str(rows)
    assert HIDDEN_CALL not in str(rows)
    assert workbench_ui.tool_trace_rows([]) == []


def test_apptest_shows_tool_chain_in_main_view_and_hides_sensitive_fields(monkeypatch):
    fake = FakeWorkbenchAPI(threads_enabled=False)
    app = _open_app(monkeypatch, fake)
    app.text_input[0].input(ANALYST_TOKEN).run()
    next(button for button in app.button if button.label == "生成报告").click().run()

    assert not app.exception
    assert not app.error
    assert "工具调用链" in [item.value for item in app.subheader]
    assert [item.value for item in app.markdown] == [
        "**1. 销售汇总** · 成功 · 12.50 ms",
        "**2. 库存快照** · 失败 · 300.00 ms",
        "**3. 库存快照** · 成功 · 25.00 ms",
        "**4. 仓库制度** · 已拒绝 · 0.50 ms",
    ]
    captions = [item.value for item in app.caption]
    assert "共 4 次调用 · 成功 2 · 拒绝 1 · 失败 1" in captions
    assert "结果摘要：销售汇总结果已写入报告" in captions
    assert "结果摘要：库存服务超时，未取得有效结果" in captions
    assert "结果摘要：已复用本次任务保存的结果" in captions
    assert "结果摘要：该依据已取得，未重复运行" in captions
    details = [expander for expander in app.expander if expander.label == "调用细节"]
    assert len(details) == 4
    assert all(expander.proto.expanded is False for expander in details)
    assert "第 1 次尝试 · 状态码 ok" in [caption.value for caption in details[0].caption]
    assert "第 2 次尝试 · 状态码 ok · 已复用保存结果" in [caption.value for caption in details[2].caption]

    rendered = _rendered_text(app)
    assert HIDDEN_KEY not in rendered
    assert HIDDEN_CALL not in rendered
    assert ANALYST_TOKEN not in rendered
    assert sha256(ANALYST_TOKEN.encode()).hexdigest() not in rendered


def test_apptest_threaded_rerun_and_history_selection(monkeypatch):
    fake = FakeWorkbenchAPI(threads_enabled=True)
    app = _open_app(monkeypatch, fake)
    app.text_input[0].input(ANALYST_TOKEN).run()

    assert not app.exception
    assert not app.error
    assert [item.value for item in app.markdown] == ["**1. 销售汇总** · 成功 · 10.00 ms"]

    next(button for button in app.button if button.label == "生成报告").click().run()
    assert not app.exception
    assert not app.error
    assert any(path.startswith("/agent/threads/thread-demo/runs/") and method == "PUT"
               for method, path in fake.requests)
    runs_box = next(box for box in app.selectbox if box.label == "会话记录")
    new_run = runs_box.value
    assert new_run != "run-old"
    assert [item.value for item in app.markdown] == [
        "**1. 销售汇总** · 成功 · 12.50 ms",
        "**2. 库存快照** · 失败 · 300.00 ms",
        "**3. 库存快照** · 成功 · 25.00 ms",
        "**4. 仓库制度** · 已拒绝 · 0.50 ms",
    ]

    app.run()
    assert not app.exception
    assert [item.value for item in app.markdown][0] == "**1. 销售汇总** · 成功 · 12.50 ms"

    next(box for box in app.selectbox if box.label == "会话记录").select("run-old").run()
    assert not app.exception
    assert [item.value for item in app.markdown] == ["**1. 销售汇总** · 成功 · 10.00 ms"]

    next(box for box in app.selectbox if box.label == "会话记录").select(new_run).run()
    assert not app.exception
    assert len(app.markdown) == 4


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
    assert [item.value for item in app.markdown] == ["**1. 权限校验** · 已拒绝 · 0.00 ms"]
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
    fake = FakeWorkbenchAPI(threads_enabled=False)
    fake.next_report = _report(task_id="report-empty", audit=[])
    app = _open_app(monkeypatch, fake)
    app.text_input[0].input(ANALYST_TOKEN).run()
    next(button for button in app.button if button.label == "生成报告").click().run()

    assert not app.exception
    assert "工具调用链" in [item.value for item in app.subheader]
    assert "本次任务没有工具调用记录。" in [item.value for item in app.caption]
    assert app.markdown == []
