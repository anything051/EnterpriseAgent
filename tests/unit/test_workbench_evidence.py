"""Synthetic Streamlit workbench checks for the EA-038 evidence view."""

from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path

import httpx
import pytest

from enterprise_rag.apps.enterprise_agent import ui as workbench_ui

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "src/enterprise_rag/apps/enterprise_agent/ui.py"
ENDPOINT = "http://workbench-evidence.test"
ANALYST_TOKEN = "analyst-evidence-token"
VIEWER_TOKEN = "viewer-evidence-token"
FORBIDDEN_TOKEN = "forbidden-evidence-token"
BROKEN_TOKEN = "broken-evidence-token"
HIDDEN_EXECUTION_KEY = "do-not-display-execution-key"
HIDDEN_CALL_ID = "do-not-display-call-id"
HIDDEN_TOKEN_FIELD = "do-not-display-token-field"
HIDDEN_DIGEST_FIELD = "do-not-display-digest-field"
HIDDEN_UNKNOWN_FIELD = "do-not-display-unknown-field"
HIDDEN_CONTENT = "do-not-display-document-content"
HIDDEN_CONTENT_HASH = "f" * 64
HIDDEN_QUERY_TOKEN = "hidden-query-token"
_UNSET = object()
DEMO_SOURCE_ID = "11111111-1111-4111-8111-111111111111"
DEMO_VERSION_ID = "22222222-2222-4222-8222-222222222222"
DEMO_UNIT_ID = "33333333-3333-4333-8333-333333333333"
SHARED_SOURCE_ID = "44444444-4444-4444-8444-444444444444"
SHARED_VERSION_ID = "55555555-5555-4555-8555-555555555555"
SHARED_UNIT_ID = "66666666-6666-4666-8666-666666666666"


def _source_response(source_text: str, *, source_id: str = DEMO_SOURCE_ID,
                     version_id: str = DEMO_VERSION_ID, unit_id: str = DEMO_UNIT_ID) -> dict:
    return {
        "document_id": source_id,
        "version_id": version_id,
        "unit_id": unit_id,
        "parser_profile_id": "synthetic-parser-profile",
        "source_text": source_text,
        "text_sha256": sha256(source_text.encode("utf-8")).hexdigest(),
        "page": None,
        "page_label": None,
        "heading_path": [],
        "start_line": None,
        "end_line": None,
        "paragraphs": [],
    }


def _evidence() -> list[dict]:
    return [
        {
            "source_type": "sql",
            "evidence_id": "ev-sales",
            "snapshot": "demo-snapshot",
            "query_id": "daily_sales_v1",
            "parameters": {"day": "2026-06-01", "region": "华东", "hidden_param": HIDDEN_UNKNOWN_FIELD},
            "data": {"order_count": 12, "units": 30, "revenue_cents": 145000, "hidden_metric": HIDDEN_UNKNOWN_FIELD},
            "content_hash": HIDDEN_CONTENT_HASH,
            "token": HIDDEN_TOKEN_FIELD,
            "identity_digest": HIDDEN_DIGEST_FIELD,
            "execution_key": HIDDEN_EXECUTION_KEY,
            "call_id": HIDDEN_CALL_ID,
            "unknown_field": HIDDEN_UNKNOWN_FIELD,
        },
        {
            "source_type": "api",
            "evidence_id": "ev-stock",
            "snapshot": "demo-snapshot",
            "endpoint": f"/inventory/A100?token={HIDDEN_QUERY_TOKEN}",
            "data": {
                "sku": "A100",
                "snapshot": "qh-2026-06-v1",
                "on_hand": 24,
                "reserved": 2,
                "safety_stock": 10,
                "hidden_metric": HIDDEN_UNKNOWN_FIELD,
            },
            "content_hash": HIDDEN_CONTENT_HASH,
            "token": HIDDEN_TOKEN_FIELD,
            "identity_digest": HIDDEN_DIGEST_FIELD,
            "unknown_field": HIDDEN_UNKNOWN_FIELD,
        },
        {
            "source_type": "document",
            "evidence_id": "ev-policy",
            "snapshot": "demo-snapshot",
            "document": {
                "source_id": DEMO_SOURCE_ID,
                "content": HIDDEN_CONTENT,
                "content_hash": HIDDEN_CONTENT_HASH,
                "locator": {
                    "version_id": DEMO_VERSION_ID,
                    "unit_id": DEMO_UNIT_ID,
                    "chunk_id": "doc-chunk-demo",
                    "start_line": 1,
                    "end_line": 2,
                    "page": 3,
                    "page_label": "P3",
                    "heading_path": ["仓库制度", "盘点差异"],
                },
            },
            "token": HIDDEN_TOKEN_FIELD,
            "identity_digest": HIDDEN_DIGEST_FIELD,
            "unknown_field": HIDDEN_UNKNOWN_FIELD,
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
            "call_id": HIDDEN_CALL_ID,
            "tool": "sales_summary",
            "status": "ok",
            "code": "ok",
            "elapsed_ms": 12.5,
            "attempt": 1,
            "evidence_id": "ev-sales",
            "execution_key": HIDDEN_EXECUTION_KEY,
        },
        {
            "call_id": "call-timeout",
            "tool": "inventory_status",
            "status": "failed",
            "code": "inventory_timeout",
            "elapsed_ms": 300.0,
            "attempt": 1,
        },
        {
            "call_id": "call-stock",
            "tool": "inventory_status",
            "status": "ok",
            "code": "ok",
            "elapsed_ms": 25.0,
            "attempt": 2,
            "evidence_id": "ev-stock",
        },
        {
            "call_id": "call-policy",
            "tool": "warehouse_policy",
            "status": "ok",
            "code": "ok",
            "elapsed_ms": 8.0,
            "attempt": 1,
            "evidence_id": "ev-policy",
            "reused": True,
        },
    ]


def _report(*, task_id: str = "report-evidence-one", audit=_UNSET, status: str = "completed",
            stop_reason: str = "done", sections=_UNSET, evidence=_UNSET,
            missing_tools=_UNSET) -> dict:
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
        "agent_steps": [],
        "retries": 0,
        "reused_results": 0,
    }


def _denied_report() -> dict:
    return _report(
        task_id="report-evidence-denied",
        status="denied",
        stop_reason="permission_denied",
        sections=[],
        evidence=[],
        missing_tools=["sales_summary"],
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
                 next_report: dict | None = None, source_outcomes: list | None = None):
        self.threads_enabled = threads_enabled
        if runs is None:
            runs = {
                "thread-demo": [{
                    "run_id": "run-demo",
                    "task": {"kind": "overview"},
                    "report": _report(task_id="run-demo"),
                }],
            }
        self.runs = runs
        self.threads = {
            thread_id: {"thread_id": thread_id, "created_at": "2026-06-01T09:00:00"}
            for thread_id in self.runs
        }
        self.next_report = next_report if next_report is not None else _report(task_id="report-new")
        self.source_outcomes = list(source_outcomes or [])
        self.requests: list[tuple[str, str]] = []

    def _role(self, headers: dict) -> str | None:
        token = str(headers.get("Authorization", "")).removeprefix("Bearer ")
        if token == ANALYST_TOKEN:
            return "analyst"
        if token == VIEWER_TOKEN:
            return "viewer"
        if token == FORBIDDEN_TOKEN:
            return "forbidden"
        if token == BROKEN_TOKEN:
            return "broken"
        return None

    def __call__(self, method: str, url: str, **kwargs) -> httpx.Response:
        path = url.removeprefix(ENDPOINT)
        self.requests.append((method, path))
        role = self._role(kwargs.get("headers") or {})
        if path == "/agent/session":
            if role == "forbidden":
                return httpx.Response(403, json={})
            if role == "broken":
                return httpx.Response(500, json={})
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
            if self.source_outcomes:
                outcome = self.source_outcomes.pop(0)
                if isinstance(outcome, Exception):
                    raise outcome
                if isinstance(outcome, httpx.Response):
                    return outcome
            _empty, _agent, _sources, source_id, version_id, unit_id = path.split("/")
            return httpx.Response(200, json=_source_response(
                "合成制度原文", source_id=source_id, version_id=version_id, unit_id=unit_id,
            ))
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
                if attribute == "json" and isinstance(value, str):
                    try:
                        value = json.dumps(json.loads(value), ensure_ascii=False)
                    except ValueError:
                        pass
                chunks.append(str(value))
    return "\n".join(chunks)


def _json_objects(app) -> list[dict]:
    objects = []
    for element in app.json:
        value = element.value
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except ValueError:
                continue
        if isinstance(value, dict):
            objects.append(value)
    return objects


def _expander_text(expander) -> str:
    chunks = []
    for attribute in ("caption", "text", "warning", "json", "markdown", "info"):
        for element in getattr(expander, attribute, []):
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


def _generate(app, token: str = ANALYST_TOKEN):
    app.text_input[0].input(token).run()
    next(button for button in app.button if button.label == "生成报告").click().run()


def test_evidence_links_unique_bidirectional_match():
    links = workbench_ui.evidence_links(_audit(), _evidence(), _sections())

    calls = links["calls"]
    assert [link["matched"] for link in calls] == [True, False, True, True]
    assert calls[0]["section_index"] == 0
    assert calls[0]["section_title"] == "销售汇总"
    assert calls[0]["order"] == 1
    assert calls[1]["reason"] == "not_ok"
    assert calls[2]["section_index"] == 1
    assert calls[2]["section_title"] == "库存快照"
    assert calls[2]["order"] == 3
    assert calls[3]["section_index"] == 2
    assert calls[3]["section_title"] == "仓库制度"

    sections = links["sections"]
    assert [link["matched"] for link in sections] == [True, True, True]
    assert [(link["call_index"], link["call_order"], link["tool"]) for link in sections] == [
        (0, 1, "销售汇总"),
        (2, 3, "库存快照"),
        (3, 4, "仓库制度"),
    ]

    serialized = str(links)
    for hidden in ("ev-sales", "ev-stock", "ev-policy", HIDDEN_CALL_ID, HIDDEN_EXECUTION_KEY):
        assert hidden not in serialized
    assert workbench_ui.evidence_links(None, None, None) == {"calls": [], "sections": []}


def test_evidence_links_section_side_failures():
    evidence = [
        {"source_type": "sql", "evidence_id": "ev-sales", "snapshot": "s", "data": {}},
        {"source_type": "api", "evidence_id": "ev-stock", "snapshot": "s", "data": {}},
        {"source_type": "sql", "evidence_id": "ev-dup", "snapshot": "s", "data": {}},
        {"source_type": "sql", "evidence_id": "ev-dup", "snapshot": "s", "data": {}},
        {"source_type": "api", "evidence_id": "ev-amb", "snapshot": "s", "data": {}},
        {"source_type": "sql", "evidence_id": "ev-shared", "snapshot": "s", "data": {}},
        {"source_type": "other", "evidence_id": "ev-unknown", "snapshot": "s"},
    ]
    sections = [
        {"title": "缺标识", "text": "x"},
        {"title": "悬空", "text": "x", "evidence_id": "ev-missing"},
        {"title": "重复", "text": "x", "evidence_id": "ev-dup"},
        {"title": "无调用", "text": "x", "evidence_id": "ev-sales"},
        {"title": "错工具", "text": "x", "evidence_id": "ev-stock"},
        {"title": "歧义", "text": "x", "evidence_id": "ev-amb"},
        {"title": "共享一", "text": "x", "evidence_id": "ev-shared"},
        {"title": "共享二", "text": "x", "evidence_id": "ev-shared"},
        {"title": "未知来源", "text": "x", "evidence_id": "ev-unknown"},
        "not-a-dict",
    ]
    audit = [
        {"tool": "sales_summary", "status": "failed", "evidence_id": "ev-sales"},
        {"tool": "sales_summary", "status": "ok", "evidence_id": "ev-stock"},
        {"tool": "inventory_status", "status": "ok", "evidence_id": "ev-amb"},
        {"tool": "inventory_status", "status": "ok", "evidence_id": "ev-amb"},
        {"tool": "sales_summary", "status": "ok", "evidence_id": "ev-shared"},
    ]

    links = workbench_ui.evidence_links(audit, evidence, sections)["sections"]

    assert [link["reason"] for link in links] == [
        "missing_id", "dangling", "duplicate_evidence", "no_call",
        "source_mismatch", "ambiguous", "ambiguous_section", "ambiguous_section",
        "unknown_source", "unknown_section",
    ]
    assert all(link["matched"] is False for link in links)
    assert [link["reason_text"] for link in links] == [
        "未关联依据", "未找到对应依据", "报告依据标识重复，未自动覆盖",
        "未找到成功关联的工具调用", "依据来源类型与工具不匹配",
        "多次成功调用关联同一依据，无法唯一匹配",
        "多个报告章节引用同一依据，无法唯一匹配",
        "多个报告章节引用同一依据，无法唯一匹配",
        "来源类型未知", "章节内容未知",
    ]


def test_evidence_links_call_side_failures():
    evidence = [
        {"source_type": "sql", "evidence_id": "ev-sales", "snapshot": "s", "data": {}},
        {"source_type": "api", "evidence_id": "ev-stock", "snapshot": "s", "data": {}},
        {"source_type": "sql", "evidence_id": "ev-dup", "snapshot": "s", "data": {}},
        {"source_type": "sql", "evidence_id": "ev-dup", "snapshot": "s", "data": {}},
        {"source_type": "api", "evidence_id": "ev-amb", "snapshot": "s", "data": {}},
        {"source_type": "sql", "evidence_id": "ev-orphan", "snapshot": "s", "data": {}},
        {"source_type": "sql", "evidence_id": "ev-shared", "snapshot": "s", "data": {}},
    ]
    sections = [
        {"title": "销售", "text": "x", "evidence_id": "ev-sales"},
        {"title": "共享一", "text": "x", "evidence_id": "ev-shared"},
        {"title": "共享二", "text": "x", "evidence_id": "ev-shared"},
        {"title": "歧义", "text": "x", "evidence_id": "ev-amb"},
    ]
    audit = [
        {"tool": "sales_summary", "status": "failed", "evidence_id": "ev-sales"},
        {"tool": "authorize_task", "status": "ok", "evidence_id": "ev-sales"},
        {"tool": "unknown_tool", "status": "ok", "evidence_id": "ev-sales"},
        {"tool": "sales_summary", "status": "ok"},
        {"tool": "sales_summary", "status": "ok", "evidence_id": "ev-missing"},
        {"tool": "sales_summary", "status": "ok", "evidence_id": "ev-dup"},
        {"tool": "sales_summary", "status": "ok", "evidence_id": "ev-stock"},
        {"tool": "sales_summary", "status": "ok", "evidence_id": "ev-orphan"},
        {"tool": "inventory_status", "status": "ok", "evidence_id": "ev-amb"},
        {"tool": "inventory_status", "status": "ok", "evidence_id": "ev-amb"},
        {"tool": "sales_summary", "status": "ok", "evidence_id": "ev-shared"},
    ]

    links = workbench_ui.evidence_links(audit, evidence, sections)["calls"]

    assert [link["reason"] for link in links] == [
        "not_ok", "no_evidence_tool", "unknown_tool", "missing_id", "dangling",
        "duplicate_evidence", "source_mismatch", "no_section", "ambiguous",
        "ambiguous", "ambiguous_section",
    ]
    assert all(link["matched"] is False for link in links)


def test_apptest_evidence_whitelist_hides_unknown_and_sensitive_fields(monkeypatch):
    fake = FakeWorkbenchAPI(threads_enabled=False)
    app = _open_app(monkeypatch, fake)
    _generate(app)

    assert not app.exception
    assert not app.error
    rendered = _rendered_text(app)
    for visible in (
        "demo-snapshot", "daily_sales_v1", "2026-06-01", "华东", "145000",
        "/inventory/A100", "A100", "24", "原文第 1–2 行", "页码 P3",
        "原文章节：仓库制度 / 盘点差异",
        "有版本定位信息", "销售额（元）", "¥1,450.00", "可用量", "22",
    ):
        assert visible in rendered
    assert "已核验" not in rendered
    business_payloads = [obj.get("业务数据") for obj in _json_objects(app) if isinstance(obj.get("业务数据"), dict)]
    assert any(payload.get("销售额（元）") == "¥1,450.00" for payload in business_payloads)
    assert any(payload.get("可用量") == 22 for payload in business_payloads)
    for hidden in (
        HIDDEN_CONTENT_HASH, HIDDEN_TOKEN_FIELD, HIDDEN_DIGEST_FIELD,
        HIDDEN_EXECUTION_KEY, HIDDEN_CALL_ID, HIDDEN_UNKNOWN_FIELD,
        HIDDEN_CONTENT, HIDDEN_QUERY_TOKEN, "ev-sales", "ev-stock", "ev-policy",
        DEMO_SOURCE_ID, DEMO_VERSION_ID, DEMO_UNIT_ID, "doc-chunk-demo",
    ):
        assert hidden not in rendered

    source_button = next(button for button in app.button if button.label == "读取完整原文单元")
    source_button.click().run()
    assert not app.exception
    assert not app.error
    assert ("GET", f"/agent/sources/{DEMO_SOURCE_ID}/{DEMO_VERSION_ID}/{DEMO_UNIT_ID}") in fake.requests
    rendered = _rendered_text(app)
    assert "合成制度原文" in rendered
    for hidden in (DEMO_SOURCE_ID, DEMO_VERSION_ID, DEMO_UNIT_ID):
        assert hidden not in rendered


def test_apptest_unknown_source_type_does_not_pass_fields_through(monkeypatch):
    report = _report(
        task_id="report-unknown-source",
        sections=[{"title": "未知来源章节", "text": "未知来源正文", "evidence_id": "ev-x"}],
        evidence=[{
            "source_type": "other",
            "evidence_id": "ev-x",
            "snapshot": "secret-snapshot",
            "token": "secret-token",
            "data": {"real": "secret-data"},
        }],
        audit=[{"tool": "sales_summary", "status": "ok", "code": "ok", "evidence_id": "ev-x"}],
    )
    fake = FakeWorkbenchAPI(threads_enabled=False, next_report=report)
    app = _open_app(monkeypatch, fake)
    _generate(app)

    assert not app.exception
    assert not app.error
    rendered = _rendered_text(app)
    assert "来源类型未知" in rendered
    assert "未匹配到唯一工具调用：来源类型未知" in rendered
    for hidden in ("secret-snapshot", "secret-token", "secret-data", "ev-x"):
        assert hidden not in rendered


def test_apptest_document_missing_locator_ids(monkeypatch):
    report = _report(
        task_id="report-doc-incomplete",
        sections=[{"title": "制度章节", "text": "制度正文", "evidence_id": "ev-doc"}],
        evidence=[{
            "source_type": "document",
            "evidence_id": "ev-doc",
            "document": {
                "locator": {
                    "version_id": "doc-version-only",
                    "start_line": 1,
                    "end_line": 2,
                },
            },
        }],
        audit=[{
            "tool": "warehouse_policy",
            "status": "ok",
            "code": "ok",
            "elapsed_ms": 1.0,
            "evidence_id": "ev-doc",
        }],
    )
    fake = FakeWorkbenchAPI(threads_enabled=False, next_report=report)
    app = _open_app(monkeypatch, fake)
    _generate(app)

    assert not app.exception
    assert not app.error
    captions = [item.value for item in app.caption]
    assert "原文第 1–2 行 · 有版本定位信息" in captions
    assert "原文定位信息不完整，无法读取完整单元。" in captions
    assert not [button for button in app.button if button.label == "读取完整原文单元"]
    rendered = _rendered_text(app)
    assert "已核验" not in rendered
    assert "doc-version-only" not in rendered


def test_apptest_malformed_scalar_fields_do_not_leak(monkeypatch):
    report = _report(
        task_id="report-malformed-fields",
        sections=[
            {"title": "销售章节", "text": "销售正文", "evidence_id": "ev-sql"},
            {"title": "制度章节", "text": "制度正文", "evidence_id": "ev-doc"},
        ],
        evidence=[
            {
                "source_type": "sql",
                "evidence_id": "ev-sql",
                "snapshot": {"token": "secret-snapshot-token"},
                "query_id": {"secret": "secret-query-id"},
                "parameters": "secret-parameters",
                "data": ["secret-data"],
            },
            {
                "source_type": "document",
                "evidence_id": "ev-doc",
                "document": {
                    "locator": {
                        "start_line": {"secret": "secret-start-line"},
                        "end_line": 2,
                        "heading_path": ["可见章节", {"secret": "secret-heading"}],
                    },
                },
            },
        ],
        audit=[
            {"tool": "sales_summary", "status": "ok", "code": "ok", "elapsed_ms": 1.0, "evidence_id": "ev-sql"},
            {"tool": "warehouse_policy", "status": "ok", "code": "ok", "elapsed_ms": 1.0, "evidence_id": "ev-doc"},
        ],
    )
    fake = FakeWorkbenchAPI(threads_enabled=False, next_report=report)
    app = _open_app(monkeypatch, fake)
    _generate(app)

    assert not app.exception
    assert not app.error
    rendered = _rendered_text(app)
    captions = [item.value for item in app.caption]
    assert "数据快照 未知" in captions
    assert "业务字段缺失。" in captions
    assert "原文第 未知–2 行 · 缺少版本定位信息" in captions
    assert "原文章节：可见章节" in captions
    for hidden in (
        "secret-snapshot-token", "secret-query-id", "secret-parameters",
        "secret-data", "secret-start-line", "secret-heading",
    ):
        assert hidden not in rendered


def test_apptest_bidirectional_jump_and_no_duplicate_requests(monkeypatch):
    fake = FakeWorkbenchAPI(threads_enabled=False)
    app = _open_app(monkeypatch, fake)
    _generate(app)

    assert not app.exception
    assert not app.error
    assert fake.requests.count(("POST", "/agent/tasks")) == 1
    captions = [item.value for item in app.caption]
    assert "关联工具调用：第 1 条 · 销售汇总 · 成功" in captions
    assert "关联工具调用：第 3 条 · 库存快照 · 成功" in captions
    assert "关联工具调用：第 4 条 · 仓库制度 · 成功" in captions
    assert "对应报告章节：第 1 节 · 销售汇总" in _rendered_text(app)

    jump_buttons = [button for button in app.button if button.label == "定位对应调用"]
    assert len(jump_buttons) == 3
    jump_buttons[1].click().run()

    assert not app.exception
    assert not app.error
    box = next(box for box in app.selectbox if box.label == "查看单次调用依据")
    assert box.value == 2
    rendered = _rendered_text(app)
    assert "对应报告章节：第 2 节 · 库存快照" in rendered
    assert "对应依据：库存 HTTP API" in rendered
    assert fake.requests.count(("POST", "/agent/tasks")) == 1

    next(button for button in app.button if button.label == "定位对应章节").click().run()
    assert not app.exception
    assert not app.error
    captions = [item.value for item in app.caption]
    assert "▶ 当前定位章节" in captions
    stock_expander = next(expander for expander in app.expander if expander.label == "库存 HTTP API")
    assert stock_expander.proto.expanded is True
    assert fake.requests.count(("POST", "/agent/tasks")) == 1

    _select_call(app, 1)
    assert not app.exception
    assert not app.error
    rendered = _rendered_text(app)
    assert "未匹配到报告依据：该次调用未成功，不参与报告采纳" in rendered
    assert "对应报告章节" not in rendered
    assert fake.requests.count(("POST", "/agent/tasks")) == 1

    _select_call(app, 3)
    assert not app.exception
    assert not app.error
    rendered = _rendered_text(app)
    assert "对应报告章节：第 3 节 · 仓库制度" in rendered
    assert "原文第 1–2 行" in rendered

    app.run()
    assert not app.exception
    assert not app.error
    assert fake.requests.count(("POST", "/agent/tasks")) == 1
    assert "对应报告章节：第 3 节 · 仓库制度" in _rendered_text(app)


def test_apptest_unmatched_sections_and_calls_are_explicit(monkeypatch):
    evidence = [
        {"source_type": "sql", "evidence_id": "ev-sales", "snapshot": "s", "data": {"revenue_cents": 1}},
        {"source_type": "api", "evidence_id": "ev-stock", "snapshot": "s", "data": {"sku": "A100"}},
        {"source_type": "sql", "evidence_id": "ev-dup", "snapshot": "s", "data": {}},
        {"source_type": "sql", "evidence_id": "ev-dup", "snapshot": "s", "data": {}},
        {"source_type": "api", "evidence_id": "ev-amb", "snapshot": "s", "data": {}},
        {"source_type": "sql", "evidence_id": "ev-shared", "snapshot": "s", "data": {}},
        {"source_type": "sql", "evidence_id": "ev-orphan", "snapshot": "s", "data": {}},
        {"source_type": "other", "evidence_id": "ev-unknown", "snapshot": "s"},
    ]
    sections = [
        {"title": "缺标识", "text": "s0"},
        {"title": "悬空", "text": "s1", "evidence_id": "ev-missing"},
        {"title": "重复", "text": "s2", "evidence_id": "ev-dup"},
        {"title": "无调用", "text": "s3", "evidence_id": "ev-sales"},
        {"title": "错工具", "text": "s4", "evidence_id": "ev-stock"},
        {"title": "歧义", "text": "s5", "evidence_id": "ev-amb"},
        {"title": "共享一", "text": "s6", "evidence_id": "ev-shared"},
        {"title": "共享二", "text": "s7", "evidence_id": "ev-shared"},
        {"title": "未知来源", "text": "s8", "evidence_id": "ev-unknown"},
    ]
    audit = [
        {"tool": "sales_summary", "status": "failed", "code": "sql_timeout", "elapsed_ms": 1.0, "evidence_id": "ev-sales"},
        {"tool": "authorize_task", "status": "ok", "code": "ok", "elapsed_ms": 1.0, "evidence_id": "ev-sales"},
        {"tool": "unknown_tool", "status": "ok", "code": "ok", "elapsed_ms": 1.0, "evidence_id": "ev-sales"},
        {"tool": "sales_summary", "status": "ok", "code": "ok", "elapsed_ms": 1.0},
        {"tool": "sales_summary", "status": "ok", "code": "ok", "elapsed_ms": 1.0, "evidence_id": "ev-missing"},
        {"tool": "sales_summary", "status": "ok", "code": "ok", "elapsed_ms": 1.0, "evidence_id": "ev-dup"},
        {"tool": "sales_summary", "status": "ok", "code": "ok", "elapsed_ms": 1.0, "evidence_id": "ev-stock"},
        {"tool": "sales_summary", "status": "ok", "code": "ok", "elapsed_ms": 1.0, "evidence_id": "ev-orphan"},
        {"tool": "inventory_status", "status": "ok", "code": "ok", "elapsed_ms": 1.0, "evidence_id": "ev-amb"},
        {"tool": "inventory_status", "status": "ok", "code": "ok", "elapsed_ms": 1.0, "evidence_id": "ev-amb"},
        {"tool": "sales_summary", "status": "ok", "code": "ok", "elapsed_ms": 1.0, "evidence_id": "ev-shared"},
    ]
    report = _report(
        task_id="report-unmatched-evidence",
        status="partial",
        stop_reason="missing_evidence",
        sections=sections,
        evidence=evidence,
        audit=audit,
    )
    fake = FakeWorkbenchAPI(threads_enabled=False, next_report=report)
    app = _open_app(monkeypatch, fake)
    _generate(app)

    assert not app.exception
    assert not app.error
    captions = [item.value for item in app.caption]
    assert "未关联依据" in captions
    assert "未找到对应依据" in captions
    assert "未匹配到唯一工具调用：报告依据标识重复，未自动覆盖" in captions
    assert "未匹配到唯一工具调用：未找到成功关联的工具调用" in captions
    assert "未匹配到唯一工具调用：依据来源类型与工具不匹配" in captions
    assert "未匹配到唯一工具调用：多次成功调用关联同一依据，无法唯一匹配" in captions
    assert "未匹配到唯一工具调用：多个报告章节引用同一依据，无法唯一匹配" in captions
    assert "未匹配到唯一工具调用：来源类型未知" in captions
    assert "采纳判定：未能确认采纳（章节未引用证据）" in captions
    assert "采纳判定：未能确认采纳（报告依据中找不到对应记录）" in captions
    assert "采纳判定：未能确认采纳（未找到成功关联的工具调用）" in captions
    assert "结果摘要：调用成功，但未能确认采纳（多个报告章节引用同一依据，无法唯一匹配）" in captions
    assert "结果摘要：销售汇总结果已纳入报告" not in captions
    assert "报告采纳：已纳入报告" not in captions
    assert "报告采纳：未纳入（该次调用未成功，不参与报告采纳）" in captions
    assert "报告采纳：未能确认采纳（调用记录缺少证据标识）" in captions
    assert "报告采纳：未能确认采纳（依据来源类型与工具不匹配）" in captions
    assert "报告采纳：未能确认采纳（多次成功调用关联同一依据，无法唯一匹配）" in captions
    assert "报告采纳：未能确认采纳（多个报告章节引用同一依据，无法唯一匹配）" in captions
    assert any("报告包含重复证据标识，未自动覆盖。" in item.value for item in app.warning)
    assert not [button for button in app.button if button.label == "定位对应调用"]

    rows = workbench_ui.tool_trace_rows(audit, evidence, sections)
    assert rows[10]["match_reason"] == "多个报告章节引用同一依据，无法唯一匹配"
    assert rows[10]["adoption"] == "未能确认采纳（多个报告章节引用同一依据，无法唯一匹配）"
    assert rows[10]["summary"] == "调用成功，但未能确认采纳（多个报告章节引用同一依据，无法唯一匹配）"

    call_reasons = [
        "未匹配到报告依据：该次调用未成功，不参与报告采纳",
        "未匹配到报告依据：该工具不产生报告依据",
        "未匹配到报告依据：未知工具，无法确认报告依据",
        "未匹配到报告依据：调用记录缺少证据标识",
        "未匹配到报告依据：报告依据中找不到对应记录",
        "未匹配到报告依据：报告依据标识重复，无法唯一匹配",
        "未匹配到报告依据：依据来源类型与工具不匹配",
        "未匹配到报告依据：报告章节未引用该依据",
        "未匹配到报告依据：多次成功调用关联同一依据，无法唯一匹配",
        "未匹配到报告依据：多次成功调用关联同一依据，无法唯一匹配",
    ]
    call_adoptions = [
        "采纳判定：未采纳（该次调用未成功）",
        "采纳判定：不适用（该工具不产生报告依据）",
        "采纳判定：未能确认采纳（未知工具，无法确认报告依据）",
        "采纳判定：未能确认采纳（调用记录缺少证据标识）",
        "采纳判定：未能确认采纳（报告依据中找不到对应记录）",
        "采纳判定：未能确认采纳（报告依据标识重复，无法唯一匹配）",
        "采纳判定：未能确认采纳（依据来源类型与工具不匹配）",
        "采纳判定：未能确认采纳（报告章节未引用该依据）",
        "采纳判定：未能确认采纳（多次成功调用关联同一依据，无法唯一匹配）",
        "采纳判定：未能确认采纳（多次成功调用关联同一依据，无法唯一匹配）",
    ]
    for index, (reason, adoption) in enumerate(zip(call_reasons, call_adoptions)):
        _select_call(app, index)
        assert not app.exception
        assert not app.error
        rendered = _rendered_text(app)
        assert reason in rendered
        assert adoption in rendered
        assert "未匹配到唯一报告章节" not in rendered

    _select_call(app, 10)
    assert not app.exception
    assert not app.error
    rendered = _rendered_text(app)
    assert "采纳判定：未能确认采纳（多个报告章节引用同一依据，无法唯一匹配）" in rendered
    assert "引用依据（未确认唯一关联）：PostgreSQL 销售汇总" in rendered
    assert "对应依据：PostgreSQL 销售汇总" not in rendered
    assert "结果摘要：销售汇总结果已纳入报告" not in rendered
    assert "未匹配到唯一报告章节：多个报告章节引用同一依据，无法唯一匹配" in rendered
    assert not [button for button in app.button if button.label == "定位对应章节"]
    for hidden in ("ev-sales", "ev-stock", "ev-dup", "ev-amb", "ev-shared", "ev-missing", "ev-orphan"):
        assert hidden not in rendered


def test_apptest_legacy_report_and_missing_fields(monkeypatch):
    legacy = {
        "status": "completed",
        "sections": [
            {"title": "旧章节", "text": "旧报告正文", "evidence_id": "ev-old"},
            {"text": "缺标题和标识"},
            "not-a-dict",
        ],
        "evidence": [
            {"evidence_id": "ev-old", "source_type": "sql", "data": {"revenue_cents": 145000}},
            {"evidence_id": "ev-dup", "source_type": "sql"},
            {"evidence_id": "ev-dup", "source_type": "sql"},
        ],
    }
    fake = FakeWorkbenchAPI(threads_enabled=False, next_report=legacy)
    app = _open_app(monkeypatch, fake)
    _generate(app)

    assert not app.exception
    assert not app.error
    assert "旧报告正文" in [item.value for item in app.text]
    captions = [item.value for item in app.caption]
    assert "未关联依据" in captions
    assert "未匹配到唯一工具调用：未找到成功关联的工具调用" in captions
    assert "采纳判定：未能确认采纳（未找到成功关联的工具调用）" in captions
    assert "未提供工具调用记录。" in captions
    assert "任务 ID 未知任务 · 耗时未知" in captions
    assert "模型调用 未知 次 · 输入 未知 Token · 输出 未知 Token" in captions
    assert "超出预算的提议：未知" in captions
    rendered = _rendered_text(app)
    assert "0.00 ms" not in rendered
    assert "¥1,450.00" in rendered
    for hidden in ("ev-old", "ev-dup"):
        assert hidden not in rendered


def test_apptest_thread_switch_resets_selection_without_cross_use(monkeypatch):
    report_b = _report(
        task_id="run-b",
        sections=[{"title": "制度章节", "text": "线程乙制度正文", "evidence_id": "ev-b-policy"}],
        evidence=[{
            "source_type": "document",
            "evidence_id": "ev-b-policy",
            "document": {
                "source_id": "doc-b-source",
                "locator": {
                    "version_id": "doc-b-version",
                    "unit_id": "doc-b-unit",
                    "start_line": 5,
                    "end_line": 6,
                    "heading_path": ["线程乙制度"],
                },
            },
        }],
        audit=[{
            "call_id": "call-b",
            "tool": "warehouse_policy",
            "status": "ok",
            "code": "ok",
            "elapsed_ms": 5.0,
            "attempt": 1,
            "evidence_id": "ev-b-policy",
        }],
    )
    runs = {
        "thread-a": [{"run_id": "run-a", "task": {"kind": "overview"}, "report": _report(task_id="run-a")}],
        "thread-b": [{"run_id": "run-b", "task": {"kind": "policy"}, "report": report_b}],
    }
    fake = FakeWorkbenchAPI(threads_enabled=True, runs=runs)
    app = _open_app(monkeypatch, fake)
    app.text_input[0].input(ANALYST_TOKEN).run()

    assert not app.exception
    assert not app.error
    _select_call(app, 2)
    next(button for button in app.button if button.label == "定位对应章节").click().run()
    assert not app.exception
    assert "▶ 当前定位章节" in [item.value for item in app.caption]
    assert "对应报告章节：第 2 节 · 库存快照" in _rendered_text(app)

    next(box for box in app.selectbox if box.label == "当前会话").select("thread-b").run()
    assert not app.exception
    assert not app.error
    rendered = _rendered_text(app)
    assert "线程乙制度正文" in rendered
    assert "对应依据：仓库制度原文" in rendered
    assert "对应报告章节：第 1 节 · 制度章节" in rendered
    assert "▶ 当前定位章节" not in [item.value for item in app.caption]
    assert "未匹配到报告依据：该次调用未成功，不参与报告采纳" not in rendered
    assert "库存快照" not in rendered
    box = next(box for box in app.selectbox if box.label == "查看单次调用依据")
    assert box.value == 0

    next(box for box in app.selectbox if box.label == "当前会话").select("thread-a").run()
    assert not app.exception
    assert not app.error
    rendered = _rendered_text(app)
    assert "线程乙制度正文" not in rendered
    assert "对应报告章节：第 1 节 · 制度章节" not in rendered
    assert "库存快照" in rendered or "销售汇总" in rendered
    assert not any(method == "POST" and path == "/agent/tasks" for method, path in fake.requests)
    assert not any(method == "PUT" for method, _path in fake.requests)


def test_apptest_multiple_document_references_source_controls_are_isolated(monkeypatch):
    document = {
        "source_type": "document",
        "evidence_id": "ev-shared-doc",
        "snapshot": "demo-snapshot",
        "document": {
            "source_id": SHARED_SOURCE_ID,
            "locator": {
                "version_id": SHARED_VERSION_ID,
                "unit_id": SHARED_UNIT_ID,
                "start_line": 1,
                "end_line": 2,
                "heading_path": ["共享制度"],
            },
        },
    }
    report = _report(
        task_id="report-multi-source",
        sections=[
            {"title": "制度引用一", "text": "引用一正文", "evidence_id": "ev-shared-doc"},
            {"title": "制度引用二", "text": "引用二正文", "evidence_id": "ev-shared-doc"},
            {"title": "销售章节", "text": "销售正文", "evidence_id": "ev-sales"},
        ],
        evidence=[_evidence()[0], document],
        audit=[
            {"tool": "sales_summary", "status": "ok", "code": "ok", "elapsed_ms": 1.0, "evidence_id": "ev-sales"},
            {"tool": "warehouse_policy", "status": "ok", "code": "ok", "elapsed_ms": 1.0, "evidence_id": "ev-shared-doc"},
        ],
    )
    source_path = f"/agent/sources/{SHARED_SOURCE_ID}/{SHARED_VERSION_ID}/{SHARED_UNIT_ID}"
    fake = FakeWorkbenchAPI(
        threads_enabled=False,
        next_report=report,
        source_outcomes=[
            httpx.Response(200, json=_source_response(
                "第一次原文", source_id=SHARED_SOURCE_ID,
                version_id=SHARED_VERSION_ID, unit_id=SHARED_UNIT_ID,
            )),
            httpx.Response(403, json={}),
            httpx.Response(200, json=_source_response(
                "第二次原文", source_id=SHARED_SOURCE_ID,
                version_id=SHARED_VERSION_ID, unit_id=SHARED_UNIT_ID,
            )),
        ],
    )
    app = _open_app(monkeypatch, fake)
    _generate(app)

    assert not app.exception
    assert not app.error
    assert fake.requests.count(("GET", source_path)) == 0
    document_expanders = [item for item in app.expander if item.label == "仓库制度原文"]
    assert len(document_expanders) == 2
    assert all("有版本定位信息" in _expander_text(item) for item in document_expanders)
    assert "已核验" not in _rendered_text(app)

    source_buttons = [item for item in app.button if item.label == "读取完整原文单元"]
    assert len(source_buttons) == 2
    source_buttons[0].click().run()
    assert not app.exception
    assert not app.error
    document_expanders = [item for item in app.expander if item.label == "仓库制度原文"]
    assert "第一次原文" in _expander_text(document_expanders[0])
    assert "第一次原文" not in _expander_text(document_expanders[1])
    assert len(document_expanders[1].warning) == 0
    assert fake.requests.count(("GET", source_path)) == 1

    source_buttons = [item for item in app.button if item.label == "读取完整原文单元"]
    source_buttons[1].click().run()
    assert not app.exception
    assert not app.error
    document_expanders = [item for item in app.expander if item.label == "仓库制度原文"]
    assert "原文读取失败：当前角色无权读取该原文。" in _expander_text(document_expanders[1])
    assert "第一次原文" not in _expander_text(document_expanders[0])
    assert len(document_expanders[0].warning) == 0
    assert fake.requests.count(("GET", source_path)) == 2
    rendered = _rendered_text(app)
    assert "销售正文" in rendered
    assert "工具调用链" in [item.value for item in app.subheader]
    assert next(item for item in app.selectbox if item.label == "查看单次调用依据").value == 0

    source_buttons = [item for item in app.button if item.label == "读取完整原文单元"]
    source_buttons[0].click().run()
    assert not app.exception
    assert not app.error
    document_expanders = [item for item in app.expander if item.label == "仓库制度原文"]
    assert "第二次原文" in _expander_text(document_expanders[0])
    assert "原文读取失败" not in _expander_text(document_expanders[1])
    assert fake.requests.count(("GET", source_path)) == 3

    app.run()
    assert not app.exception
    assert not app.error
    assert fake.requests.count(("GET", source_path)) == 3
    rendered = _rendered_text(app)
    assert "第二次原文" not in rendered
    for hidden in (SHARED_SOURCE_ID, SHARED_VERSION_ID, SHARED_UNIT_ID, "ev-shared-doc"):
        assert hidden not in rendered


def test_apptest_source_timeout_is_local_and_not_refetched(monkeypatch):
    report = _report(
        task_id="report-source-timeout",
        sections=[
            {"title": "销售章节", "text": "销售正文", "evidence_id": "ev-sales"},
            {"title": "制度章节", "text": "制度正文", "evidence_id": "ev-doc"},
        ],
        evidence=[
            _evidence()[0],
            {
                "source_type": "document",
                "evidence_id": "ev-doc",
                "document": {
                    "source_id": "doc-timeout-source",
                    "locator": {
                        "version_id": "doc-timeout-version",
                        "unit_id": "doc-timeout-unit",
                        "start_line": 3,
                        "end_line": 4,
                    },
                },
            },
        ],
        audit=[
            {"tool": "sales_summary", "status": "ok", "code": "ok", "elapsed_ms": 1.0, "evidence_id": "ev-sales"},
            {"tool": "warehouse_policy", "status": "ok", "code": "ok", "elapsed_ms": 1.0, "evidence_id": "ev-doc"},
        ],
    )
    source_path = "/agent/sources/doc-timeout-source/doc-timeout-version/doc-timeout-unit"
    fake = FakeWorkbenchAPI(
        threads_enabled=False,
        next_report=report,
        source_outcomes=[httpx.ReadTimeout("source timeout")],
    )
    app = _open_app(monkeypatch, fake)
    _generate(app)
    assert fake.requests.count(("GET", source_path)) == 0

    next(item for item in app.button if item.label == "读取完整原文单元").click().run()
    assert not app.exception
    assert not app.error
    rendered = _rendered_text(app)
    assert "原文读取失败：原文服务超时或暂不可用。" in rendered
    assert "source timeout" not in rendered
    assert "销售正文" in rendered
    assert "工具调用链" in [item.value for item in app.subheader]
    assert next(item for item in app.selectbox if item.label == "查看单次调用依据").value == 0
    assert fake.requests.count(("GET", source_path)) == 1

    app.run()
    assert not app.exception
    assert not app.error
    assert fake.requests.count(("GET", source_path)) == 1
    assert "原文读取失败" not in _rendered_text(app)


def test_apptest_business_amounts_and_available_quantity_mark_missing_unknown(monkeypatch):
    report = _report(
        task_id="report-business-derivations",
        sections=[
            {"title": "缺销售额", "text": "缺销售额正文", "evidence_id": "ev-sales-missing"},
            {"title": "一分钱", "text": "一分钱正文", "evidence_id": "ev-sales-cent"},
            {"title": "缺预留", "text": "缺预留正文", "evidence_id": "ev-stock-partial"},
        ],
        evidence=[
            {
                "source_type": "sql",
                "evidence_id": "ev-sales-missing",
                "snapshot": "s",
                "data": {"order_count": 3},
            },
            {
                "source_type": "sql",
                "evidence_id": "ev-sales-cent",
                "snapshot": "s",
                "data": {"revenue_cents": 1},
            },
            {
                "source_type": "api",
                "evidence_id": "ev-stock-partial",
                "snapshot": "s",
                "data": {"sku": "A100", "on_hand": 8},
            },
        ],
        audit=[
            {"tool": "sales_summary", "status": "ok", "code": "ok", "elapsed_ms": 1.0, "evidence_id": "ev-sales-missing"},
            {"tool": "sales_summary", "status": "ok", "code": "ok", "elapsed_ms": 1.0, "evidence_id": "ev-sales-cent"},
            {"tool": "inventory_status", "status": "ok", "code": "ok", "elapsed_ms": 1.0, "evidence_id": "ev-stock-partial"},
        ],
    )
    fake = FakeWorkbenchAPI(threads_enabled=False, next_report=report)
    app = _open_app(monkeypatch, fake)
    _generate(app)

    assert not app.exception
    assert not app.error
    business_payloads = [
        item["业务数据"] for item in _json_objects(app)
        if isinstance(item.get("业务数据"), dict)
    ]
    assert any(
        payload.get("订单数") == 3 and payload.get("销售额（元）") == "未知"
        for payload in business_payloads
    )
    assert any(
        payload.get("销售额（分）") == 1 and payload.get("销售额（元）") == "¥0.01"
        for payload in business_payloads
    )
    assert any(
        payload.get("在库") == 8 and payload.get("可用量") == "未知"
        for payload in business_payloads
    )
    assert not any(payload.get("可用量") == 0 for payload in business_payloads)
    rendered = _rendered_text(app)
    assert "销售额（元）" in rendered
    assert "可用量" in rendered
    assert "¥0.01" in rendered


def test_apptest_focus_sync_clears_when_reversing_from_different_section(monkeypatch):
    fake = FakeWorkbenchAPI(threads_enabled=False)
    app = _open_app(monkeypatch, fake)
    _generate(app)
    assert fake.requests.count(("POST", "/agent/tasks")) == 1

    next(item for item in app.button if item.label == "定位对应章节").click().run()
    assert not app.exception
    assert not app.error
    assert "▶ 当前定位章节" in [item.value for item in app.caption]

    jump_buttons = [item for item in app.button if item.label == "定位对应调用"]
    assert len(jump_buttons) == 3
    jump_buttons[1].click().run()
    assert not app.exception
    assert not app.error
    assert "▶ 当前定位章节" not in [item.value for item in app.caption]
    assert next(item for item in app.selectbox if item.label == "查看单次调用依据").value == 2
    assert "对应报告章节：第 2 节 · 库存快照" in _rendered_text(app)
    assert fake.requests.count(("POST", "/agent/tasks")) == 1

    next(item for item in app.button if item.label == "定位对应章节").click().run()
    assert "▶ 当前定位章节" in [item.value for item in app.caption]
    _select_call(app, 3)
    assert not app.exception
    assert not app.error
    assert "▶ 当前定位章节" not in [item.value for item in app.caption]
    assert next(item for item in app.selectbox if item.label == "查看单次调用依据").value == 3
    assert "对应报告章节：第 3 节 · 仓库制度" in _rendered_text(app)
    assert fake.requests.count(("POST", "/agent/tasks")) == 1

    app.run()
    assert not app.exception
    assert not app.error
    assert fake.requests.count(("POST", "/agent/tasks")) == 1


def test_apptest_run_thread_and_identity_switch_reset_evidence_state(monkeypatch):
    report_a1 = _report(task_id="run-a1")
    report_a2 = _report(
        task_id="run-a2",
        sections=[{"title": "销售二", "text": "运行二正文", "evidence_id": "ev-sales"}],
        evidence=[_evidence()[0]],
        audit=[_audit()[0]],
    )
    report_b = _report(
        task_id="run-b1",
        sections=[{"title": "制度二", "text": "线程二正文", "evidence_id": "ev-policy"}],
        evidence=[_evidence()[2]],
        audit=[_audit()[3]],
    )
    runs = {
        "thread-a": [
            {"run_id": "run-a1", "task": {"kind": "overview"}, "report": report_a1},
            {"run_id": "run-a2", "task": {"kind": "sales"}, "report": report_a2},
        ],
        "thread-b": [
            {"run_id": "run-b1", "task": {"kind": "policy"}, "report": report_b},
        ],
    }
    fake = FakeWorkbenchAPI(threads_enabled=True, runs=runs)
    app = _open_app(monkeypatch, fake)
    app.text_input[0].input(ANALYST_TOKEN).run()
    assert not app.exception
    assert not app.error

    next(item for item in app.button if item.label == "定位对应章节").click().run()
    assert "▶ 当前定位章节" in [item.value for item in app.caption]
    next(item for item in app.selectbox if item.label == "会话记录").select("run-a2").run()
    assert not app.exception
    assert not app.error
    assert "运行二正文" in _rendered_text(app)
    assert "▶ 当前定位章节" not in [item.value for item in app.caption]
    assert next(item for item in app.selectbox if item.label == "会话记录").value == "run-a2"
    assert next(item for item in app.selectbox if item.label == "查看单次调用依据").value == 0

    next(item for item in app.button if item.label == "定位对应章节").click().run()
    assert "▶ 当前定位章节" in [item.value for item in app.caption]
    next(item for item in app.selectbox if item.label == "当前会话").select("thread-b").run()
    assert not app.exception
    assert not app.error
    assert "线程二正文" in _rendered_text(app)
    assert "▶ 当前定位章节" not in [item.value for item in app.caption]
    assert next(item for item in app.selectbox if item.label == "会话记录").value == "run-b1"
    assert next(item for item in app.selectbox if item.label == "查看单次调用依据").value == 0

    next(item for item in app.button if item.label == "定位对应章节").click().run()
    assert "▶ 当前定位章节" in [item.value for item in app.caption]
    next(item for item in app.selectbox if item.label == "当前会话").select("thread-a").run()
    assert not app.exception
    assert not app.error
    rendered = _rendered_text(app)
    assert "线程二正文" not in rendered
    assert "▶ 当前定位章节" not in [item.value for item in app.caption]
    assert next(item for item in app.selectbox if item.label == "会话记录").value == "run-a1"
    assert next(item for item in app.selectbox if item.label == "查看单次调用依据").value == 0

    _select_call(app, 2)
    next(item for item in app.button if item.label == "定位对应章节").click().run()
    assert "▶ 当前定位章节" in [item.value for item in app.caption]
    app.text_input[0].input(VIEWER_TOKEN).run()
    assert not app.exception
    assert not app.error
    rendered = _rendered_text(app)
    assert "▶ 当前定位章节" not in [item.value for item in app.caption]
    assert "对应报告章节：第 2 节 · 库存快照" not in rendered
    assert next(item for item in app.selectbox if item.label == "会话记录").value == "run-a1"
    assert next(item for item in app.selectbox if item.label == "查看单次调用依据").value == 0
    assert not any(method == "POST" and path == "/agent/tasks" for method, path in fake.requests)
    assert not any(method == "PUT" for method, _path in fake.requests)

    app.run()
    assert not app.exception
    assert not app.error
    assert "▶ 当前定位章节" not in [item.value for item in app.caption]
    assert next(item for item in app.selectbox if item.label == "查看单次调用依据").value == 0
    assert not any(method == "POST" and path == "/agent/tasks" for method, path in fake.requests)
    assert not any(method == "PUT" for method, _path in fake.requests)


def test_apptest_permission_and_exception_regression(monkeypatch):
    fake = FakeWorkbenchAPI(threads_enabled=False)
    app = _open_app(monkeypatch, fake)
    _generate(app)
    assert not app.exception
    assert not app.error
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
    assert any("当前角色无权执行" in item.value for item in app.warning)
    rendered = _rendered_text(app)
    for hidden in (ANALYST_TOKEN, VIEWER_TOKEN, sha256(VIEWER_TOKEN.encode()).hexdigest()):
        assert hidden not in rendered

    app.text_input[0].input(FORBIDDEN_TOKEN).run()
    assert not app.exception
    assert any("当前角色无权执行此操作。" in item.value for item in app.error)
    assert "工具调用链" not in [item.value for item in app.subheader]
    assert FORBIDDEN_TOKEN not in _rendered_text(app)

    app.text_input[0].input(BROKEN_TOKEN).run()
    assert not app.exception
    assert any("请求失败（HTTP 500）" in item.value for item in app.error)
    assert BROKEN_TOKEN not in _rendered_text(app)
