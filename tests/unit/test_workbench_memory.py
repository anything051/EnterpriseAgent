"""Synthetic Streamlit workbench checks for the EA-039 read-only memory view."""

from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path

import httpx
import pytest

from enterprise_rag.apps.enterprise_agent import ui as workbench_ui

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "src/enterprise_rag/apps/enterprise_agent/ui.py"
ENDPOINT = "http://workbench-memory.test"
ANALYST_TOKEN = "analyst-memory-token"
VIEWER_TOKEN = "viewer-memory-token"
FORBIDDEN_TOKEN = "forbidden-memory-token"
BROKEN_TOKEN = "broken-memory-token"
HIDDEN_TOKEN_FIELD = "do-not-display-token"
HIDDEN_IDENTITY_DIGEST = "do-not-display-identity"
HIDDEN_OWNER_DIGEST = "do-not-display-owner"
HIDDEN_OWNER_ID = "do-not-display-owner-id"
HIDDEN_EXECUTION_KEY = "do-not-display-execution-key"
HIDDEN_MEMORY_ID = "do-not-display-memory-id"
HIDDEN_RUN_ID = "do-not-display-run-id"
HIDDEN_SOURCE = "thread:do-not-display-thread/run:do-not-display-run/semantic:do-not-display"
HIDDEN_SOURCE_SESSION = "do-not-display-session"
HIDDEN_FACT_KEY = "do-not-display-fact-key"
HIDDEN_SUPERSEDES = "do-not-display-supersedes"
HIDDEN_SUPERSEDED_BY = "do-not-display-superseded-by"
HIDDEN_STATUS_CODE = "do-not-display-status-code"
HIDDEN_UNKNOWN_FIELD = "do-not-display-unknown-field"
HIDDEN_REAL_DATA = "do-not-display-real-data"
HIDDEN_CONTENT_HASH = "do-not-display-content-hash"
_UNSET = object()


def _memory_item(tier: str, content, **overrides) -> dict:
    item = {
        "memory_id": HIDDEN_MEMORY_ID,
        "tier": tier,
        "content": content,
        "source": HIDDEN_SOURCE,
        "source_session": HIDDEN_SOURCE_SESSION,
        "thread_id": "thread-a",
        "run_id": HIDDEN_RUN_ID,
        "created_at": "2026-06-01T09:00:00+00:00",
        "occurred_at": "2026-06-01T09:00:00+00:00",
        "confidence": None,
        "fact_key": HIDDEN_FACT_KEY,
        "kind": None,
        "active": True,
        "supersedes": HIDDEN_SUPERSEDES,
        "superseded_by": HIDDEN_SUPERSEDED_BY,
        "invalidation_reason": None,
        "valid_until": None,
        "score": HIDDEN_UNKNOWN_FIELD,
        "token": HIDDEN_TOKEN_FIELD,
        "identity_digest": HIDDEN_IDENTITY_DIGEST,
        "owner_digest": HIDDEN_OWNER_DIGEST,
        "owner_id": HIDDEN_OWNER_ID,
        "execution_key": HIDDEN_EXECUTION_KEY,
        "content_hash": HIDDEN_CONTENT_HASH,
        "unknown_field": HIDDEN_UNKNOWN_FIELD,
    }
    item.update(overrides)
    return item


def _analyst_memories() -> dict:
    return {
        "working": [
            _memory_item("working", "当前任务：汇总华东销售"),
        ],
        "episodic": [
            _memory_item("episodic", "历史会话摘要：盘点差异已登记"),
        ],
        "semantic": [
            _memory_item(
                "semantic", "偏好：回答保持简洁", kind="preference",
                confidence=0.85, valid_until="2999-01-01T00:00:00+00:00",
            ),
            _memory_item(
                "semantic", "旧事实：盘点差异 24 小时", thread_id="thread-old",
                active=False, invalidation_reason="expired", kind="fact", confidence=0.95,
                valid_until="2000-01-01T00:00:00+00:00",
            ),
            _memory_item(
                "semantic", "被替代事实：旧值班人", active=False,
                invalidation_reason="superseded", kind="fact", confidence=0.8,
            ),
            _memory_item(
                "semantic", "未知状态事实", active=False,
                invalidation_reason=HIDDEN_STATUS_CODE, kind=HIDDEN_STATUS_CODE,
                confidence=None, valid_until="not-a-date",
            ),
        ],
        "unknown_tier": [{"content": HIDDEN_REAL_DATA}],
        "token": HIDDEN_TOKEN_FIELD,
        "identity_digest": HIDDEN_IDENTITY_DIGEST,
        "owner_digest": HIDDEN_OWNER_DIGEST,
        "execution_key": HIDDEN_EXECUTION_KEY,
        "unknown_field": HIDDEN_UNKNOWN_FIELD,
    }


def _report(task_id: str = "report-memory-one") -> dict:
    return {
        "task_id": task_id,
        "status": "completed",
        "stop_reason": "done",
        "sections": [],
        "evidence": [],
        "missing_tools": [],
        "audit": [],
        "model_calls": 0,
        "dropped_calls": 0,
        "elapsed_ms": 1.0,
        "input_tokens": 0,
        "output_tokens": 0,
        "agent_steps": [],
        "retries": 0,
        "reused_results": 0,
    }


class FakeWorkbenchAPI:
    """In-memory stand-in for the EnterpriseAgent API used by the Streamlit UI."""

    def __init__(self, *, threads_enabled: bool = False, runs: dict | None = None,
                 memories: dict | None = None, memory_errors: dict | None = None,
                 next_report: dict | None = None):
        self.threads_enabled = threads_enabled
        if runs is None:
            runs = {
                "thread-a": [{
                    "run_id": "run-a1",
                    "task": {"kind": "overview"},
                    "report": _report("report-a1"),
                }],
            }
        self.runs = runs
        self.threads = {
            thread_id: {"thread_id": thread_id, "created_at": "2026-06-01T09:00:00"}
            for thread_id in self.runs
        }
        self.memories = dict(memories or {})
        self.memory_errors = dict(memory_errors or {})
        self.next_report = next_report if next_report is not None else _report("report-new")
        self.requests: list[tuple[str, str]] = []
        self.memory_requests: list[dict] = []

    def _token(self, headers: dict) -> str:
        return str(headers.get("Authorization", "")).removeprefix("Bearer ")

    def _role(self, headers: dict) -> str | None:
        token = self._token(headers)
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
        headers = kwargs.get("headers") or {}
        token = self._token(headers)
        role = self._role(headers)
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
        if path == "/agent/memories" and method == "GET":
            params = dict(kwargs.get("params") or {})
            self.memory_requests.append({"token": token, "params": params})
            outcome = self.memory_errors.get(token)
            if isinstance(outcome, Exception):
                raise outcome
            if isinstance(outcome, int):
                return httpx.Response(outcome, json={})
            payload = self.memories.get(token, {"working": [], "episodic": [], "semantic": []})
            if callable(payload):
                payload = payload(params)
            return httpx.Response(200, json=payload)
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
                self.runs.setdefault(thread_id, []).insert(0, {
                    "run_id": run_id,
                    "task": {"kind": "overview"},
                    "report": self.next_report,
                })
                return httpx.Response(200, json={})
        if path == "/agent/tasks" and method == "POST":
            return httpx.Response(200, json=self.next_report)
        if path == "/agent/demo/policy":
            return httpx.Response(200, json={})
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


def _expander_text(expander) -> str:
    chunks = []
    for attribute in ("caption", "text", "warning", "json", "markdown", "info"):
        for element in getattr(expander, attribute, []):
            value = getattr(element, "value", None)
            if value is not None:
                chunks.append(str(value))
    return "\n".join(chunks)


def _all_text(app) -> str:
    chunks = [_rendered_text(app)]
    for expander in app.expander:
        chunks.append(_expander_text(expander))
    return "\n".join(chunks)


def _open_app(monkeypatch, fake: FakeWorkbenchAPI):
    AppTest = pytest.importorskip("streamlit.testing.v1").AppTest
    monkeypatch.setenv("ENTERPRISE_AGENT_API_URL", ENDPOINT)
    monkeypatch.setattr(httpx.Client, "request", fake)
    return AppTest.from_file(str(APP)).run()


def _enter_token(app, token: str):
    app.text_input[0].input(token).run()


def test_memory_sections_whitelist_status_and_missing_fields():
    now = datetime(2026, 6, 2, 0, 0, tzinfo=timezone.utc)
    payload = {
        "working": [_memory_item("working", "工作记忆正文")],
        "episodic": [_memory_item("episodic", "历史摘要正文", thread_id="thread-old")],
        "semantic": [
            _memory_item(
                "semantic", "有效偏好", kind="preference", confidence=0.85,
                valid_until="2026-06-03T00:00:00Z",
            ),
            _memory_item(
                "semantic", "已过期待确认", active=True,
                valid_until="2026-06-01T00:00:00Z",
            ),
            _memory_item(
                "semantic", "已过期", active=False, invalidation_reason="expired",
                valid_until="2026-06-01T00:00:00Z",
            ),
            _memory_item(
                "semantic", "被替代", active=False, invalidation_reason="superseded",
            ),
            _memory_item(
                "semantic", "保留历史", active=False,
                invalidation_reason="superseded_by_newer",
            ),
            {
                "content": "缺失字段",
                "invalidation_reason": HIDDEN_STATUS_CODE,
                "valid_until": "not-a-date",
                "kind": HIDDEN_STATUS_CODE,
                "confidence": True,
            },
            "not-a-dict",
        ],
        "unknown_tier": [{"content": HIDDEN_REAL_DATA}],
    }

    sections = workbench_ui.memory_sections(payload, current_thread="thread-a", now=now)

    working = sections["working"]["items"][0]
    assert working["source"] == "当前会话最近任务"
    assert working["scope"] == "当前会话 · 仅当前身份可见"
    assert working["status"] == "有效"
    assert working["validity"] == "未设置（长期有效）"
    assert working["reason"] == "未失效"
    assert working["kind"] == "未知"
    assert working["confidence"] == "未知"
    assert working["occurred_at"] == "2026-06-01 09:00 UTC"

    episodic = sections["episodic"]["items"][0]
    assert episodic["source"] == "会话结束摘要（其他历史会话）"
    assert episodic["scope"] == "本人历史会话 · 仅当前身份可见"

    semantic = sections["semantic"]["items"]
    assert semantic[0]["validity"] == "至 2026-06-03 00:00 UTC"
    assert semantic[0]["status"] == "有效"
    assert semantic[0]["kind"] == "偏好"
    assert semantic[0]["confidence"] == "0.85"
    assert semantic[1]["status"] == "已过期"
    assert semantic[2]["status"] == "已过期"
    assert semantic[2]["reason"] == "已过期"
    assert semantic[3]["status"] == "已失效（被新事实替代）"
    assert semantic[3]["reason"] == "已被新事实替代"
    assert semantic[4]["status"] == "已失效（已有更新事实，本行保留）"
    assert semantic[5]["status"] == "状态未知"
    assert semantic[5]["validity"] == "未知"
    assert semantic[5]["reason"] == "原因未知"
    assert semantic[5]["kind"] == "未知类型"
    assert semantic[5]["confidence"] == "未知"
    assert semantic[5]["occurred_at"] == "未知"
    assert semantic[5]["created_at"] == "未知"
    assert semantic[6]["content"] == "内容未知"
    assert semantic[6]["status"] == "状态未知"

    all_values = "\n".join(
        str(value)
        for section in sections.values()
        for row in section["items"]
        for value in row.values()
    )
    for hidden in (
        HIDDEN_MEMORY_ID, HIDDEN_RUN_ID, HIDDEN_SOURCE, HIDDEN_SOURCE_SESSION,
        HIDDEN_FACT_KEY, HIDDEN_SUPERSEDES, HIDDEN_SUPERSEDED_BY, HIDDEN_STATUS_CODE,
        HIDDEN_UNKNOWN_FIELD, HIDDEN_REAL_DATA, HIDDEN_TOKEN_FIELD,
        HIDDEN_IDENTITY_DIGEST, HIDDEN_OWNER_DIGEST, HIDDEN_OWNER_ID,
        HIDDEN_EXECUTION_KEY, HIDDEN_CONTENT_HASH, "not-a-dict", "not-a-date",
    ):
        assert hidden not in all_values

    missing = workbench_ui.memory_sections({"working": []}, current_thread=None, now=now)
    assert missing["working"] == {"known": True, "items": []}
    assert missing["episodic"] == {"known": False, "items": []}
    assert missing["semantic"] == {"known": False, "items": []}
    assert workbench_ui.memory_sections(None)["working"]["known"] is False


def test_apptest_three_tier_memory_whitelist_and_read_only(monkeypatch):
    fake = FakeWorkbenchAPI(threads_enabled=False, memories={ANALYST_TOKEN: _analyst_memories()})
    app = _open_app(monkeypatch, fake)
    _enter_token(app, ANALYST_TOKEN)

    assert not app.exception
    assert not app.error
    text = _all_text(app)
    for visible in (
        "记忆（只读）", "工作记忆", "情景记忆", "语义记忆",
        "当前任务：汇总华东销售", "历史会话摘要：盘点差异已登记",
        "偏好：回答保持简洁", "旧事实：盘点差异 24 小时",
        "被替代事实：旧值班人", "未知状态事实",
        "来源：任务记录 · 归属范围：仅当前身份可见",
        "来源：会话结束摘要（本人历史会话） · 归属范围：本人历史会话 · 仅当前身份可见",
        "有效期：未设置（长期有效）", "有效期：至 2999-01-01 00:00 UTC",
        "有效期：未知", "已过期", "已失效（被新事实替代）",
        "失效原因：已过期", "失效原因：已被新事实替代", "失效原因：原因未知",
        "类型：偏好", "置信度：0.85", "类型：未知类型",
        "发生时间：2026-06-01 09:00 UTC", "记录时间：2026-06-01 09:00 UTC",
    ):
        assert visible in text
    for hidden in (
        HIDDEN_TOKEN_FIELD, HIDDEN_IDENTITY_DIGEST, HIDDEN_OWNER_DIGEST,
        HIDDEN_OWNER_ID, HIDDEN_EXECUTION_KEY, HIDDEN_MEMORY_ID, HIDDEN_RUN_ID,
        HIDDEN_SOURCE, HIDDEN_SOURCE_SESSION, HIDDEN_FACT_KEY, HIDDEN_SUPERSEDES,
        HIDDEN_SUPERSEDED_BY, HIDDEN_STATUS_CODE, HIDDEN_UNKNOWN_FIELD,
        HIDDEN_REAL_DATA, HIDDEN_CONTENT_HASH, "not-a-date",
    ):
        assert hidden not in text
    assert len(fake.memory_requests) == 1
    assert fake.memory_requests[0]["params"] == {"include_inactive": "true"}
    assert not any(
        method in {"POST", "PUT", "DELETE"} and path.startswith("/agent/memories")
        for method, path in fake.requests
    )
    assert all("删除" not in button.label and "写入" not in button.label for button in app.button)


def test_apptest_memory_thread_switch_and_rerun_no_duplicate(monkeypatch):
    def memory_for(params: dict) -> dict:
        thread_id = params.get("thread_id")
        if thread_id == "thread-a":
            return {
                "working": [_memory_item("working", "甲线程工作记忆", thread_id="thread-a")],
                "episodic": [],
                "semantic": [],
            }
        return {
            "working": [_memory_item("working", "乙线程工作记忆", thread_id="thread-b")],
            "episodic": [],
            "semantic": [],
        }

    runs = {
        "thread-a": [{
            "run_id": "run-a1", "task": {"kind": "overview"}, "report": _report("report-a1"),
        }],
        "thread-b": [
            {"run_id": "run-b1", "task": {"kind": "policy"}, "report": _report("report-b1")},
            {"run_id": "run-b2", "task": {"kind": "policy"}, "report": _report("report-b2")},
        ],
    }
    fake = FakeWorkbenchAPI(
        threads_enabled=True, runs=runs, memories={ANALYST_TOKEN: memory_for},
    )
    app = _open_app(monkeypatch, fake)
    _enter_token(app, ANALYST_TOKEN)

    assert not app.exception
    assert not app.error
    text = _all_text(app)
    assert "甲线程工作记忆" in text
    assert "乙线程工作记忆" not in text
    assert "归属范围：当前会话 · 仅当前身份可见" in text
    assert len(fake.memory_requests) == 1
    assert fake.memory_requests[0]["params"] == {
        "include_inactive": "true", "thread_id": "thread-a",
    }

    app.run()
    assert not app.exception
    assert not app.error
    assert len(fake.memory_requests) == 1

    next(box for box in app.selectbox if box.label == "当前会话").select("thread-b").run()
    assert not app.exception
    assert not app.error
    text = _all_text(app)
    assert "乙线程工作记忆" in text
    assert "甲线程工作记忆" not in text
    assert len(fake.memory_requests) == 2
    assert fake.memory_requests[1]["params"] == {
        "include_inactive": "true", "thread_id": "thread-b",
    }

    next(box for box in app.selectbox if box.label == "会话记录").select("run-b2").run()
    assert not app.exception
    assert not app.error
    assert "乙线程工作记忆" in _all_text(app)
    assert len(fake.memory_requests) == 2

    next(box for box in app.selectbox if box.label == "当前会话").select("thread-a").run()
    assert not app.exception
    assert not app.error
    text = _all_text(app)
    assert "甲线程工作记忆" in text
    assert "乙线程工作记忆" not in text
    assert len(fake.memory_requests) == 3
    assert fake.memory_requests[2]["params"] == {
        "include_inactive": "true", "thread_id": "thread-a",
    }

    app.run()
    assert not app.exception
    assert not app.error
    assert len(fake.memory_requests) == 3


def test_apptest_memory_identity_switch_does_not_leak(monkeypatch):
    analyst_payload = {
        "working": [],
        "episodic": [_memory_item("episodic", "分析员私有情景记忆")],
        "semantic": [],
    }
    viewer_payload = {
        "working": [],
        "episodic": [_memory_item("episodic", "查阅员私有情景记忆")],
        "semantic": [],
    }
    fake = FakeWorkbenchAPI(
        threads_enabled=False,
        memories={ANALYST_TOKEN: analyst_payload, VIEWER_TOKEN: viewer_payload},
    )
    app = _open_app(monkeypatch, fake)
    _enter_token(app, ANALYST_TOKEN)
    assert "分析员私有情景记忆" in _all_text(app)
    assert "查阅员私有情景记忆" not in _all_text(app)
    assert len(fake.memory_requests) == 1

    app.run()
    assert len(fake.memory_requests) == 1

    _enter_token(app, VIEWER_TOKEN)
    assert not app.exception
    assert not app.error
    text = _all_text(app)
    assert "查阅员私有情景记忆" in text
    assert "分析员私有情景记忆" not in text
    assert len(fake.memory_requests) == 2
    assert fake.memory_requests[1]["token"] == VIEWER_TOKEN

    _enter_token(app, ANALYST_TOKEN)
    assert not app.exception
    assert not app.error
    text = _all_text(app)
    assert "分析员私有情景记忆" in text
    assert "查阅员私有情景记忆" not in text
    assert len(fake.memory_requests) == 3
    for hidden in (
        ANALYST_TOKEN, VIEWER_TOKEN,
        sha256(ANALYST_TOKEN.encode()).hexdigest(),
        sha256(VIEWER_TOKEN.encode()).hexdigest(),
    ):
        assert hidden not in text


def test_apptest_memory_missing_and_unknown_fields_are_explicit(monkeypatch):
    payload = {
        "working": [
            {"content": "缺少字段的记忆"},
            "not-a-dict",
        ],
        "episodic": "not-a-list",
        "semantic": [{
            "content": "未知状态事实",
            "active": False,
            "invalidation_reason": HIDDEN_STATUS_CODE,
            "kind": HIDDEN_STATUS_CODE,
            "confidence": True,
            "valid_until": "not-a-date",
            "occurred_at": "not-a-date",
            "created_at": 123,
        }],
        "unknown_tier": [{"content": HIDDEN_REAL_DATA}],
        "token": HIDDEN_TOKEN_FIELD,
    }
    fake = FakeWorkbenchAPI(threads_enabled=False, memories={ANALYST_TOKEN: payload})
    app = _open_app(monkeypatch, fake)
    _enter_token(app, ANALYST_TOKEN)

    assert not app.exception
    assert not app.error
    text = _all_text(app)
    for visible in (
        "缺少字段的记忆", "内容未知", "状态未知", "有效期：未知",
        "失效原因：原因未知", "类型：未知类型", "置信度：未知",
        "发生时间：未知", "记录时间：未知", "情景记忆：未知", "未知状态事实",
    ):
        assert visible in text
    for hidden in (
        HIDDEN_STATUS_CODE, HIDDEN_TOKEN_FIELD, HIDDEN_REAL_DATA,
        "not-a-dict", "not-a-list", "not-a-date",
    ):
        assert hidden not in text

    fake.memories[ANALYST_TOKEN] = ["not-an-object"]
    app.text_input[0].input(VIEWER_TOKEN).run()
    app.text_input[0].input(ANALYST_TOKEN).run()
    assert not app.exception
    assert not app.error
    text = _all_text(app)
    assert "记忆数据未知。" in text
    assert "not-an-object" not in text


def test_apptest_memory_permission_and_exception_regression(monkeypatch):
    fake = FakeWorkbenchAPI(
        threads_enabled=False,
        memory_errors={ANALYST_TOKEN: 403, VIEWER_TOKEN: 500},
    )
    app = _open_app(monkeypatch, fake)
    _enter_token(app, ANALYST_TOKEN)

    assert not app.exception
    assert not app.error
    assert any("当前角色无权查看记忆" in item.value for item in app.warning)
    assert "分析任务" in [item.value for item in app.subheader]
    assert len(fake.memory_requests) == 1

    app.run()
    assert not app.exception
    assert not app.error
    assert len(fake.memory_requests) == 1

    next(button for button in app.button if button.label == "生成报告").click().run()
    assert not app.exception
    assert not app.error
    assert "业务报告" in [item.value for item in app.subheader]
    assert any("当前角色无权查看记忆" in item.value for item in app.warning)
    assert len(fake.memory_requests) == 2

    _enter_token(app, VIEWER_TOKEN)
    assert not app.exception
    assert not app.error
    assert any("记忆读取失败" in item.value for item in app.warning)
    assert len(fake.memory_requests) == 3

    fake.memory_errors[ANALYST_TOKEN] = 404
    _enter_token(app, ANALYST_TOKEN)
    assert not app.exception
    assert not app.error
    assert any("记忆功能未启用或不可用" in item.value for item in app.caption)

    fake.memory_errors[VIEWER_TOKEN] = httpx.ConnectError("connection refused")
    _enter_token(app, VIEWER_TOKEN)
    assert not app.exception
    assert not app.error
    assert any("记忆服务暂不可用" in item.value for item in app.warning)

    _enter_token(app, FORBIDDEN_TOKEN)
    assert not app.exception
    assert any("当前角色无权执行此操作。" in item.value for item in app.error)
    assert "记忆（只读）" not in [item.value for item in app.subheader]

    _enter_token(app, BROKEN_TOKEN)
    assert not app.exception
    assert any("请求失败（HTTP 500）" in item.value for item in app.error)
    assert "记忆（只读）" not in [item.value for item in app.subheader]
    for hidden in (ANALYST_TOKEN, VIEWER_TOKEN, FORBIDDEN_TOKEN, BROKEN_TOKEN):
        assert hidden not in _all_text(app)
