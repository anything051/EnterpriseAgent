"""Synthetic Streamlit workbench checks for the EA-039F read-only memory view."""

from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path

import httpx
import pytest

from enterprise_rag.apps.enterprise_agent import ui as workbench_ui
from enterprise_rag.apps.enterprise_agent.memory import MemoryService, SQLiteMemoryStore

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
_WHITELIST_KEYS = {
    "tier", "tier_label", "content", "source", "scope", "status", "validity",
    "reason", "occurred_at", "created_at", "kind", "confidence", "locatable",
    "replaces", "replaced_by", "relation_note",
}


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
    for key, value in overrides.items():
        if value is _UNSET:
            item.pop(key, None)
        else:
            item[key] = value
    return item


def _semantic_item(
    memory_id: str,
    content: str,
    *,
    fact_key: str = "fact:test",
    occurred_at: str = "2026-06-01T09:00:00+00:00",
    active: bool = True,
    reason: str | None = None,
    supersedes: str | None = None,
    superseded_by: str | None = None,
    valid_until: str | None = None,
) -> dict:
    return _memory_item(
        "semantic", content,
        memory_id=memory_id,
        fact_key=fact_key,
        occurred_at=occurred_at,
        active=active,
        invalidation_reason=reason,
        supersedes=supersedes,
        superseded_by=superseded_by,
        valid_until=valid_until,
    )


def _composite_relation_payload() -> dict:
    return {
        "working": [],
        "episodic": [],
        "semantic": [
            _semantic_item(
                "sem-conflict-a-old", "冲突旧甲", fact_key="fact:conflict-a",
                active=False, reason="superseded", superseded_by="sem-conflict-a-new",
            ),
            _semantic_item(
                "sem-conflict-a-new", "冲突新甲", fact_key="fact:conflict-a",
                occurred_at="2026-06-02T09:00:00+00:00",
                supersedes="sem-conflict-a-old", superseded_by="sem-conflict-a-old",
            ),
            _semantic_item(
                "sem-conflict-b-new", "冲突新乙", fact_key="fact:conflict-b",
                occurred_at="2026-06-02T09:00:00+00:00",
                supersedes="sem-conflict-b-old", superseded_by="sem-conflict-b-old",
            ),
            _semantic_item(
                "sem-conflict-b-old", "冲突旧乙", fact_key="fact:conflict-b",
                active=False, reason="superseded", superseded_by="sem-conflict-b-new",
            ),
            _semantic_item(
                "sem-self-old", "自指旧", fact_key="fact:self",
                active=False, reason="superseded", superseded_by="sem-self-new",
            ),
            _semantic_item(
                "sem-self-new", "自指新", fact_key="fact:self",
                occurred_at="2026-06-02T09:00:00+00:00",
                supersedes="sem-self-old", superseded_by="sem-self-new",
            ),
            _semantic_item(
                "sem-active-old", "有效却声明被替代", fact_key="fact:active",
                superseded_by="sem-active-new",
            ),
            _semantic_item(
                "sem-active-new", "有效却声明替代", fact_key="fact:active",
                occurred_at="2026-06-02T09:00:00+00:00", supersedes="sem-active-old",
            ),
            _semantic_item(
                "sem-cycle-a", "回指循环甲", fact_key="fact:cycle",
                active=False, reason="superseded",
                supersedes="sem-cycle-c", superseded_by="sem-cycle-b",
            ),
            _semantic_item(
                "sem-cycle-b", "回指循环乙", fact_key="fact:cycle",
                active=False, reason="superseded",
                supersedes="sem-cycle-a", superseded_by="sem-cycle-c",
            ),
            _semantic_item(
                "sem-cycle-c", "回指循环丙", fact_key="fact:cycle",
                active=False, reason="superseded",
                supersedes="sem-cycle-b", superseded_by="sem-cycle-a",
            ),
            _semantic_item(
                "sem-legal-old", "合法旧链", fact_key="fact:legal",
                active=False, reason="superseded", superseded_by="sem-legal-new",
            ),
            _semantic_item(
                "sem-legal-new", "合法新链", fact_key="fact:legal",
                occurred_at="2026-06-02T09:00:00+00:00", supersedes="sem-legal-old",
            ),
        ],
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


def _linked_report(
    task_id: str,
    title: str,
    text: str,
    evidence_id: str = "ev-sales",
) -> dict:
    report = _report(task_id)
    report.update({
        "sections": [{"title": title, "text": text, "evidence_id": evidence_id}],
        "evidence": [{
            "source_type": "sql",
            "evidence_id": evidence_id,
            "snapshot": "合成快照",
            "data": {"order_count": 2, "units": 3, "revenue_cents": 145000},
        }],
        "audit": [{
            "tool": "sales_summary",
            "status": "ok",
            "code": "ok",
            "elapsed_ms": 1.0,
            "attempt": 1,
            "evidence_id": evidence_id,
        }],
    })
    return report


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
        if path == "/agent/demo/policy" and method == "POST":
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


def _click(app, label: str):
    next(button for button in app.button if button.label == label).click().run()
    return app


def _assert_no_memory_writes(fake: FakeWorkbenchAPI) -> None:
    assert not any(
        method in {"POST", "PUT", "PATCH", "DELETE"} and path.startswith("/agent/memories")
        for method, path in fake.requests
    )


def test_memory_sections_filter_threads_status_and_whitelist():
    now = datetime(2026, 6, 2, 0, 0, tzinfo=timezone.utc)
    payload = {
        "working": [
            _memory_item("working", "匹配工作项", thread_id="thread-a", run_id="run-a1"),
            _memory_item("working", "缺失线程正文", thread_id=_UNSET, run_id="run-a1"),
            _memory_item("working", "错配线程正文", thread_id="thread-b", run_id="run-b1"),
            "not-a-dict",
        ],
        "episodic": [
            _memory_item("episodic", "同线程情景", thread_id="thread-a", run_id="run-a1"),
            _memory_item("episodic", "其他线程情景", thread_id="thread-b", run_id="run-b1"),
            _memory_item("episodic", "未知线程情景", thread_id=_UNSET, run_id="run-a1"),
        ],
        "semantic": [
            _memory_item(
                "semantic", "有效偏好", kind="preference", confidence=0.85,
                valid_until="2026-06-03T00:00:00Z",
            ),
            _memory_item(
                "semantic", "active 但已过期", active=True,
                valid_until="2026-06-01T00:00:00Z",
            ),
            _memory_item(
                "semantic", "失效原因过期", active=False,
                invalidation_reason="expired", valid_until=None,
            ),
            _memory_item(
                "semantic", "被替代", active=False, invalidation_reason="superseded",
            ),
            _memory_item(
                "semantic", "保留历史", active=False,
                invalidation_reason="superseded_by_newer",
            ),
            _memory_item("semantic", "未设到期", active=True, valid_until=None),
            _memory_item("semantic", "缺失有效期", active=True, valid_until=_UNSET),
            _memory_item(
                "semantic", "缺失状态", active=_UNSET, valid_until=None,
                invalidation_reason=_UNSET, kind=_UNSET, confidence=_UNSET,
            ),
            _memory_item(
                "semantic", "过期优先", active=False,
                invalidation_reason="superseded", valid_until="2026-06-01T00:00:00Z",
            ),
            "not-a-dict",
        ],
        "unknown_tier": [{"content": HIDDEN_REAL_DATA}],
        "token": HIDDEN_TOKEN_FIELD,
    }

    sections = workbench_ui.memory_sections(
        payload, current_thread="thread-a", now=now, current_run_ids={"run-a1"},
    )

    working = sections["working"]["items"]
    assert [row["content"] for row in working] == ["匹配工作项"]
    assert working[0]["source"] == "当前会话最近任务"
    assert working[0]["scope"] == "当前会话 · 仅当前身份可见"
    assert working[0]["locatable"] is True
    assert working[0]["validity"] == "未设置到期时间"
    assert "长期有效" not in working[0]["validity"]

    episodic = sections["episodic"]["items"]
    assert [row["source"] for row in episodic] == [
        "会话结束摘要（当前会话）",
        "会话结束摘要（其他历史会话）",
        "会话结束摘要（来源会话未知）",
    ]
    assert [row["scope"] for row in episodic] == [
        "当前会话 · 仅当前身份可见",
        "本人历史会话 · 仅当前身份可见",
        "仅当前身份可见",
    ]
    assert [row["locatable"] for row in episodic] == [True, False, False]

    semantic = sections["semantic"]["items"]
    assert semantic[0]["status"] == "有效"
    assert semantic[0]["validity"] == "至 2026-06-03 00:00 UTC"
    assert semantic[0]["reason"] == "未失效"
    assert semantic[0]["kind"] == "偏好"
    assert semantic[0]["confidence"] == "0.85"
    assert semantic[1]["status"] == "已过期"
    assert semantic[1]["reason"] == "已过期"
    assert "未失效" not in semantic[1]["status"] and "未失效" not in semantic[1]["reason"]
    assert semantic[2]["status"] == "已过期"
    assert semantic[2]["reason"] == "已过期"
    assert semantic[3]["status"] == "已失效（被新事实替代）"
    assert semantic[3]["reason"] == "已被新事实替代"
    assert semantic[4]["status"] == "已失效（已有更新事实，本行保留）"
    assert semantic[4]["reason"] == "已有更新事实，本行保留"
    assert semantic[5]["status"] == "有效"
    assert semantic[5]["validity"] == "未设置到期时间"
    assert semantic[5]["reason"] == "未失效"
    assert semantic[6]["status"] == "状态未知"
    assert semantic[6]["validity"] == "未知"
    assert semantic[6]["reason"] == "到期时间未知"
    assert semantic[7]["status"] == "状态未知"
    assert semantic[7]["reason"] == "原因未知"
    assert semantic[8]["status"] == "已过期"
    assert semantic[8]["reason"] == "已过期"
    assert semantic[9]["content"] == "内容未知"
    assert semantic[9]["status"] == "状态未知"

    for section in sections.values():
        for row in section["items"]:
            assert set(row) == _WHITELIST_KEYS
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
        HIDDEN_EXECUTION_KEY, HIDDEN_CONTENT_HASH, "not-a-dict",
        "缺失线程正文", "错配线程正文",
    ):
        assert hidden not in all_values

    no_thread = workbench_ui.memory_sections(payload, current_thread=None, now=now)
    assert no_thread["working"]["items"] == []
    missing = workbench_ui.memory_sections({"working": []}, current_thread=None, now=now)
    assert missing["working"] == {"known": True, "items": []}
    assert missing["episodic"] == {"known": False, "items": []}
    assert workbench_ui.memory_sections(None)["working"]["known"] is False


def test_apptest_memory_requires_explicit_click_and_thread_switch_clears(monkeypatch):
    def memory_for(params: dict) -> dict:
        thread_id = params.get("thread_id")
        if thread_id == "thread-a":
            return {
                "working": [_memory_item("working", "甲线程记忆", thread_id="thread-a", run_id="run-a1")],
                "episodic": [], "semantic": [],
            }
        return {
            "working": [_memory_item("working", "乙线程记忆", thread_id="thread-b", run_id="run-b1")],
            "episodic": [], "semantic": [],
        }

    runs = {
        "thread-a": [{
            "run_id": "run-a1", "task": {"kind": "overview"}, "report": _report("report-a1"),
        }],
        "thread-b": [{
            "run_id": "run-b1", "task": {"kind": "policy"}, "report": _report("report-b1"),
        }],
    }
    fake = FakeWorkbenchAPI(
        threads_enabled=True, runs=runs, memories={ANALYST_TOKEN: memory_for},
    )
    app = _open_app(monkeypatch, fake)
    _enter_token(app, ANALYST_TOKEN)

    assert not app.exception
    assert not app.error
    assert fake.memory_requests == []
    assert "甲线程记忆" not in _all_text(app)
    assert "乙线程记忆" not in _all_text(app)
    assert "加载记忆" in [button.label for button in app.button]

    app.run()
    assert fake.memory_requests == []

    next(box for box in app.selectbox if box.label == "当前会话").select("thread-b").run()
    assert fake.memory_requests == []
    assert "加载记忆" in [button.label for button in app.button]

    _click(app, "加载记忆")
    assert len(fake.memory_requests) == 1
    assert fake.memory_requests[0]["params"] == {
        "include_inactive": "true", "thread_id": "thread-b",
    }
    assert "乙线程记忆" in _all_text(app)
    assert "甲线程记忆" not in _all_text(app)

    app.run()
    assert len(fake.memory_requests) == 1
    assert "刷新记忆" in [button.label for button in app.button]

    _click(app, "刷新记忆")
    assert len(fake.memory_requests) == 2
    assert fake.memory_requests[1]["params"] == {
        "include_inactive": "true", "thread_id": "thread-b",
    }

    next(box for box in app.selectbox if box.label == "当前会话").select("thread-a").run()
    assert len(fake.memory_requests) == 2
    assert "乙线程记忆" not in _all_text(app)
    assert "甲线程记忆" not in _all_text(app)
    assert "加载记忆" in [button.label for button in app.button]

    _click(app, "加载记忆")
    assert len(fake.memory_requests) == 3
    assert fake.memory_requests[2]["params"] == {
        "include_inactive": "true", "thread_id": "thread-a",
    }
    assert "甲线程记忆" in _all_text(app)
    _assert_no_memory_writes(fake)


def test_apptest_memory_failure_retry_clears_stale_values(monkeypatch):
    fake = FakeWorkbenchAPI(
        threads_enabled=False,
        memories={ANALYST_TOKEN: {
            "working": [], "episodic": [_memory_item("episodic", "第一次记忆")], "semantic": [],
        }},
        memory_errors={ANALYST_TOKEN: 500},
    )
    app = _open_app(monkeypatch, fake)
    _enter_token(app, ANALYST_TOKEN)
    assert fake.memory_requests == []

    _click(app, "加载记忆")
    assert len(fake.memory_requests) == 1
    assert "记忆读取失败" in _all_text(app)
    assert "重试读取" in [button.label for button in app.button]

    fake.memory_errors.pop(ANALYST_TOKEN, None)
    _click(app, "重试读取")
    assert len(fake.memory_requests) == 2
    assert "第一次记忆" in _all_text(app)
    assert "刷新记忆" in [button.label for button in app.button]

    fake.memory_errors[ANALYST_TOKEN] = httpx.ReadTimeout("memory timeout")
    _click(app, "刷新记忆")
    assert len(fake.memory_requests) == 3
    text = _all_text(app)
    assert "第一次记忆" not in text
    assert "记忆服务暂不可用" in text
    assert "重试读取" in [button.label for button in app.button]

    fake.memory_errors.pop(ANALYST_TOKEN, None)
    fake.memories[ANALYST_TOKEN] = {
        "working": [], "episodic": [_memory_item("episodic", "第二次记忆")], "semantic": [],
    }
    _click(app, "重试读取")
    assert len(fake.memory_requests) == 4
    text = _all_text(app)
    assert "第二次记忆" in text
    assert "第一次记忆" not in text
    _assert_no_memory_writes(fake)


def test_apptest_memory_logout_invalid_and_same_token_relogin_clear_cache(monkeypatch):
    fake = FakeWorkbenchAPI(
        threads_enabled=False,
        memories={
            ANALYST_TOKEN: {
                "working": [], "episodic": [_memory_item("episodic", "分析员独占记忆")], "semantic": [],
            },
            VIEWER_TOKEN: {
                "working": [], "episodic": [_memory_item("episodic", "查阅员独占记忆")], "semantic": [],
            },
        },
    )
    app = _open_app(monkeypatch, fake)
    _enter_token(app, ANALYST_TOKEN)
    _click(app, "加载记忆")
    assert "分析员独占记忆" in _all_text(app)
    assert len(fake.memory_requests) == 1

    app.text_input[0].input(VIEWER_TOKEN).run()
    assert not app.exception
    assert not app.error
    assert "分析员独占记忆" not in _all_text(app)
    assert "查阅员独占记忆" not in _all_text(app)
    assert "加载记忆" in [button.label for button in app.button]
    assert len(fake.memory_requests) == 1
    _click(app, "加载记忆")
    assert len(fake.memory_requests) == 2
    assert "查阅员独占记忆" in _all_text(app)
    assert "分析员独占记忆" not in _all_text(app)

    app.text_input[0].input("").run()
    assert not app.exception
    assert "查阅员独占记忆" not in _all_text(app)
    assert "记忆（只读）" not in [item.value for item in app.subheader]
    assert len(fake.memory_requests) == 2

    _enter_token(app, VIEWER_TOKEN)
    assert not app.exception
    assert "查阅员独占记忆" not in _all_text(app)
    assert "加载记忆" in [button.label for button in app.button]
    assert len(fake.memory_requests) == 2
    _click(app, "加载记忆")
    assert len(fake.memory_requests) == 3
    assert "查阅员独占记忆" in _all_text(app)

    app.text_input[0].input(FORBIDDEN_TOKEN).run()
    assert not app.exception
    assert any("当前角色无权执行此操作。" in item.value for item in app.error)
    assert "查阅员独占记忆" not in _all_text(app)

    _enter_token(app, VIEWER_TOKEN)
    assert not app.exception
    assert "查阅员独占记忆" not in _all_text(app)
    assert len(fake.memory_requests) == 3
    _click(app, "加载记忆")
    assert len(fake.memory_requests) == 4

    app.text_input[0].input(BROKEN_TOKEN).run()
    assert not app.exception
    assert any("请求失败（HTTP 500）" in item.value for item in app.error)
    _enter_token(app, VIEWER_TOKEN)
    assert not app.exception
    assert "查阅员独占记忆" not in _all_text(app)
    assert len(fake.memory_requests) == 4
    assert "加载记忆" in [button.label for button in app.button]
    for hidden in (ANALYST_TOKEN, VIEWER_TOKEN, FORBIDDEN_TOKEN, BROKEN_TOKEN):
        assert hidden not in _all_text(app)
    _assert_no_memory_writes(fake)


def test_apptest_memory_working_filter_cross_thread_sources_and_plain_text(monkeypatch):
    payload = {
        "working": [
            _memory_item(
                "working", "匹配工作项 **保留字面量** <script>x</script>",
                thread_id="thread-a", run_id="run-a1",
            ),
            _memory_item("working", "缺失线程正文", thread_id=_UNSET, run_id="run-a1"),
            _memory_item("working", "错配线程正文", thread_id="thread-b", run_id="run-b1"),
        ],
        "episodic": [
            _memory_item("episodic", "当前情景正文", thread_id="thread-a", run_id="run-a1"),
            _memory_item("episodic", "其他线程情景正文", thread_id="thread-b", run_id="run-b1"),
            _memory_item("episodic", "未知线程情景正文", thread_id=_UNSET, run_id="run-a1"),
        ],
        "semantic": [
            _memory_item("semantic", "当前语义正文", thread_id="thread-a", run_id="run-a1"),
            _memory_item("semantic", "其他线程语义正文", thread_id="thread-b", run_id="run-b1"),
            _memory_item("semantic", "未知线程语义正文", thread_id=_UNSET, run_id="run-a1"),
        ],
        "unknown_tier": [{"content": HIDDEN_REAL_DATA}],
        "token": HIDDEN_TOKEN_FIELD,
        "identity_digest": HIDDEN_IDENTITY_DIGEST,
        "owner_digest": HIDDEN_OWNER_DIGEST,
        "execution_key": HIDDEN_EXECUTION_KEY,
        "unknown_field": HIDDEN_UNKNOWN_FIELD,
    }
    runs = {
        "thread-a": [{
            "run_id": "run-a1", "task": {"kind": "overview"}, "report": _report("report-a1"),
        }],
        "thread-b": [{
            "run_id": "run-b1", "task": {"kind": "policy"}, "report": _report("report-b1"),
        }],
    }
    fake = FakeWorkbenchAPI(
        threads_enabled=True, runs=runs, memories={ANALYST_TOKEN: payload},
    )
    app = _open_app(monkeypatch, fake)
    _enter_token(app, ANALYST_TOKEN)
    _click(app, "加载记忆")

    assert not app.exception
    assert not app.error
    text = _all_text(app)
    literal = "匹配工作项 **保留字面量** <script>x</script>"
    assert literal in text
    assert literal in [item.value for item in app.text]
    assert not any(literal in item.value for item in app.markdown)
    assert "缺失线程正文" not in text
    assert "错配线程正文" not in text
    assert "来源：当前会话最近任务" in text
    assert text.count("来源：当前会话最近任务") == 1
    assert "来源：会话结束摘要（当前会话） · 归属范围：当前会话 · 仅当前身份可见" in text
    assert "来源：会话结束摘要（其他历史会话） · 归属范围：本人历史会话 · 仅当前身份可见" in text
    assert "来源：会话结束摘要（来源会话未知） · 归属范围：仅当前身份可见" in text
    assert "来源：抽取的事实/偏好（当前会话）" in text
    assert "来源：抽取的事实/偏好（其他历史会话）" in text
    assert "来源：抽取的事实/偏好（来源会话未知）" in text
    for hidden in (
        HIDDEN_TOKEN_FIELD, HIDDEN_IDENTITY_DIGEST, HIDDEN_OWNER_DIGEST,
        HIDDEN_OWNER_ID, HIDDEN_EXECUTION_KEY, HIDDEN_MEMORY_ID, HIDDEN_RUN_ID,
        HIDDEN_SOURCE, HIDDEN_SOURCE_SESSION, HIDDEN_FACT_KEY, HIDDEN_SUPERSEDES,
        HIDDEN_SUPERSEDED_BY, HIDDEN_STATUS_CODE, HIDDEN_UNKNOWN_FIELD,
        HIDDEN_REAL_DATA, HIDDEN_CONTENT_HASH,
    ):
        assert hidden not in text
    _assert_no_memory_writes(fake)


def test_apptest_memory_source_locate_same_thread_and_037_038_linkage(monkeypatch):
    report_a1 = _linked_report("report-a1", "甲报告标题", "甲报告正文", "ev-a1")
    report_a2 = _linked_report("report-a2", "乙报告标题", "乙报告正文", "ev-a2")
    report_b = _linked_report("report-b", "跨线程报告标题", "跨线程报告正文", "ev-b")
    runs = {
        "thread-a": [
            {"run_id": "run-a1", "task": {"kind": "overview"}, "report": report_a1},
            {"run_id": "run-a2", "task": {"kind": "sales"}, "report": report_a2},
        ],
        "thread-b": [
            {"run_id": "run-b1", "task": {"kind": "policy"}, "report": report_b},
        ],
    }
    payload = {
        "working": [],
        "episodic": [
            _memory_item("episodic", "同线程可定位记忆", thread_id="thread-a", run_id="run-a2"),
            _memory_item("episodic", "跨线程记忆", thread_id="thread-b", run_id="run-b1"),
            _memory_item("episodic", "同线程缺运行记忆", thread_id="thread-a", run_id="run-missing"),
            _memory_item("episodic", "缺线程记忆", thread_id=_UNSET, run_id="run-a1"),
        ],
        "semantic": [],
    }
    fake = FakeWorkbenchAPI(
        threads_enabled=True, runs=runs, memories={ANALYST_TOKEN: payload},
    )
    app = _open_app(monkeypatch, fake)
    _enter_token(app, ANALYST_TOKEN)

    assert not app.exception
    assert not app.error
    assert fake.memory_requests == []
    assert "甲报告正文" in _all_text(app)
    assert "跨线程报告正文" not in _all_text(app)

    _click(app, "加载记忆")
    assert len(fake.memory_requests) == 1
    locate_buttons = [button for button in app.button if button.label == "定位来源运行"]
    assert len(locate_buttons) == 1
    text = _all_text(app)
    assert "同线程可定位记忆" in text
    assert "跨线程记忆" in text
    assert "来源不属于当前会话，不可跨会话定位。" in text
    assert "来源运行无法确认，未提供定位入口。" in text

    locate_buttons[0].click().run()
    assert not app.exception
    assert not app.error
    assert next(box for box in app.selectbox if box.label == "会话记录").value == "run-a2"
    text = _all_text(app)
    assert "乙报告正文" in text
    assert "甲报告正文" not in text
    assert "跨线程报告正文" not in text
    assert "工具调用链" in [item.value for item in app.subheader]
    assert "定位对应章节" in [button.label for button in app.button]
    assert "定位对应调用" in [button.label for button in app.button]
    assert "对应依据：PostgreSQL 销售汇总" in text
    assert len(fake.memory_requests) == 1
    assert not any(path.endswith("/resume") for _method, path in fake.requests)
    assert not any(
        method in {"POST", "PUT"} and "/agent/threads/" in path
        for method, path in fake.requests
    )

    _click(app, "定位对应章节")
    assert "▶ 当前定位章节" in [item.value for item in app.caption]
    _click(app, "定位对应调用")
    assert not app.exception
    assert not app.error
    assert next(box for box in app.selectbox if box.label == "查看单次调用依据").value == 0

    app.text_input[0].input("").run()
    _enter_token(app, ANALYST_TOKEN)
    assert not app.exception
    assert not app.error
    assert len(fake.memory_requests) == 1
    assert next(box for box in app.selectbox if box.label == "会话记录").value == "run-a1"
    assert "甲报告正文" in _all_text(app)
    assert "乙报告正文" not in _all_text(app)
    assert "加载记忆" in [button.label for button in app.button]
    _assert_no_memory_writes(fake)


@pytest.mark.parametrize(
    ("outcome", "expected"),
    [
        (404, "记忆功能未启用或不可用。"),
        (403, "记忆读取失败：当前角色无权查看记忆。"),
        (httpx.ReadTimeout("memory timeout"), "记忆读取失败：记忆服务暂不可用。"),
        (
            {"working": [], "episodic": [], "semantic": []},
            "工作记忆：暂无与当前会话匹配的记录",
        ),
    ],
)
def test_apptest_memory_failure_modes_keep_report_visible(monkeypatch, outcome, expected):
    report = _linked_report("report-visible", "报告标题", "报告正文", "ev-visible")
    memories = {ANALYST_TOKEN: outcome} if isinstance(outcome, dict) else {}
    memory_errors = {ANALYST_TOKEN: outcome} if not isinstance(outcome, dict) else {}
    fake = FakeWorkbenchAPI(
        threads_enabled=False, memories=memories, memory_errors=memory_errors,
        next_report=report,
    )
    app = _open_app(monkeypatch, fake)
    _enter_token(app, ANALYST_TOKEN)
    _click(app, "生成报告")
    assert not app.exception
    assert not app.error
    assert "报告正文" in _all_text(app)

    _click(app, "加载记忆")
    assert not app.exception
    assert not app.error
    assert "报告正文" in _all_text(app)
    assert expected in _all_text(app)
    assert "记忆（只读）" in [item.value for item in app.subheader]
    _assert_no_memory_writes(fake)


def test_apptest_memory_permission_denied_on_refresh_clears_old_and_retry(monkeypatch):
    fake = FakeWorkbenchAPI(
        threads_enabled=False,
        memories={ANALYST_TOKEN: {
            "working": [], "episodic": [_memory_item("episodic", "旧权限记忆")], "semantic": [],
        }},
    )
    app = _open_app(monkeypatch, fake)
    _enter_token(app, ANALYST_TOKEN)
    _click(app, "加载记忆")
    assert "旧权限记忆" in _all_text(app)

    fake.memory_errors[ANALYST_TOKEN] = 403
    _click(app, "刷新记忆")
    text = _all_text(app)
    assert "旧权限记忆" not in text
    assert "记忆读取失败：当前角色无权查看记忆。" in text
    assert "重试读取" in [button.label for button in app.button]

    fake.memory_errors.pop(ANALYST_TOKEN, None)
    fake.memories[ANALYST_TOKEN] = {
        "working": [], "episodic": [_memory_item("episodic", "恢复权限记忆")], "semantic": [],
    }
    _click(app, "重试读取")
    text = _all_text(app)
    assert "恢复权限记忆" in text
    assert "旧权限记忆" not in text
    assert len(fake.memory_requests) == 3
    _assert_no_memory_writes(fake)


def test_memory_sections_direct_supersession_chain_and_late_row():
    now = datetime(2026, 6, 10, tzinfo=timezone.utc)
    payload = {
        "working": [], "episodic": [],
        "semantic": [
            _semantic_item(
                "sem-c", "最新偏好", occurred_at="2026-06-03T09:00:00+00:00",
                supersedes="sem-b",
            ),
            _semantic_item(
                "sem-a", "最早偏好", occurred_at="2026-06-01T09:00:00+00:00",
                active=False, reason="superseded", superseded_by="sem-b",
            ),
            _semantic_item(
                "sem-b", "中间偏好", occurred_at="2026-06-02T09:00:00+00:00",
                active=False, reason="superseded",
                supersedes="sem-a", superseded_by="sem-c",
            ),
            _semantic_item(
                "sem-late", "迟到旧偏好", occurred_at="2026-06-02T12:00:00+00:00",
                active=False, reason="superseded_by_newer", superseded_by="sem-c",
            ),
        ],
    }

    items = workbench_ui.memory_sections(payload, now=now)["semantic"]["items"]

    assert items[0]["replaces"] == {
        "index": 3, "status": "已失效（被新事实替代）", "mode": "bidirectional",
    }
    assert items[0]["replaced_by"] is None
    assert items[1]["replaced_by"] == {
        "index": 3, "status": "已失效（被新事实替代）", "mode": "bidirectional",
    }
    assert items[1]["replaces"] is None
    assert items[2]["replaces"] == {
        "index": 2, "status": "已失效（被新事实替代）", "mode": "bidirectional",
    }
    assert items[2]["replaced_by"] == {
        "index": 1, "status": "有效", "mode": "bidirectional",
    }
    assert items[3]["replaced_by"] == {
        "index": 1, "status": "有效", "mode": "unidirectional",
    }
    assert items[3]["replaces"] is None
    assert all(item["relation_note"] is None for item in items)
    values = "\n".join(str(value) for item in items for value in item.values())
    for hidden in ("sem-a", "sem-b", "sem-c", "sem-late"):
        assert hidden not in values


def test_memory_sections_relation_degradation_matrix():
    now = datetime(2026, 6, 10, tzinfo=timezone.utc)

    def rows(*semantic):
        payload = {"working": [], "episodic": [], "semantic": list(semantic)}
        return workbench_ui.memory_sections(payload, now=now)["semantic"]["items"]

    missing = rows(_semantic_item(
        "sem-old", "缺目标", active=False, reason="superseded",
        superseded_by="sem-hidden-target",
    ))
    assert missing[0]["replaced_by"] is None and missing[0]["replaces"] is None
    assert missing[0]["relation_note"] == workbench_ui.MEMORY_RELATION_UNVERIFIED
    assert "sem-hidden-target" not in str(missing)

    duplicated = rows(
        _semantic_item(
            "sem-dup", "重复旧", active=False, reason="superseded", superseded_by="sem-new",
        ),
        _semantic_item("sem-dup", "重复旧二"),
        _semantic_item(
            "sem-new", "重复新", occurred_at="2026-06-02T09:00:00+00:00",
            supersedes="sem-dup",
        ),
    )
    assert all(item["replaced_by"] is None and item["replaces"] is None for item in duplicated)
    assert any(
        item["relation_note"] == workbench_ui.MEMORY_RELATION_UNVERIFIED
        for item in duplicated
    )

    self_reference = rows(_semantic_item(
        "sem-self", "自指", active=False, reason="superseded", superseded_by="sem-self",
    ))
    assert self_reference[0]["replaced_by"] is None
    assert self_reference[0]["relation_note"] == workbench_ui.MEMORY_RELATION_UNVERIFIED

    cycle = rows(
        _semantic_item(
            "sem-a", "循环甲", active=False, reason="superseded",
            supersedes="sem-c", superseded_by="sem-b",
        ),
        _semantic_item(
            "sem-b", "循环乙", active=False, reason="superseded",
            supersedes="sem-a", superseded_by="sem-c",
        ),
        _semantic_item(
            "sem-c", "循环丙", active=False, reason="superseded",
            supersedes="sem-b", superseded_by="sem-a",
        ),
    )
    assert all(item["replaced_by"] is None and item["replaces"] is None for item in cycle)
    assert all(item["relation_note"] == workbench_ui.MEMORY_RELATION_CYCLE for item in cycle)

    cross_key = rows(
        _semantic_item(
            "sem-a", "跨键旧", fact_key="fact:a", active=False, reason="superseded",
            superseded_by="sem-b",
        ),
        _semantic_item(
            "sem-b", "跨键新", fact_key="fact:b", occurred_at="2026-06-02T09:00:00+00:00",
            supersedes="sem-a",
        ),
    )
    assert all(item["replaced_by"] is None and item["replaces"] is None for item in cross_key)
    assert all(
        item["relation_note"] == workbench_ui.MEMORY_RELATION_UNVERIFIED
        for item in cross_key
    )

    active_pointer = rows(
        _semantic_item("sem-a", "有效却带被替代", active=True, superseded_by="sem-b"),
        _semantic_item(
            "sem-b", "有效却带替代", occurred_at="2026-06-02T09:00:00+00:00",
            supersedes="sem-a",
        ),
    )
    assert all(item["replaced_by"] is None and item["replaces"] is None for item in active_pointer)
    assert all(
        item["relation_note"] == workbench_ui.MEMORY_RELATION_CONFLICT
        for item in active_pointer
    )

    missing_reciprocal = rows(
        _semantic_item(
            "sem-a", "缺回指旧", active=False, reason="superseded", superseded_by="sem-b",
        ),
        _semantic_item(
            "sem-b", "缺回指新", occurred_at="2026-06-02T09:00:00+00:00",
        ),
    )
    assert missing_reciprocal[0]["replaced_by"] is None
    assert missing_reciprocal[0]["relation_note"] == workbench_ui.MEMORY_RELATION_INCOMPLETE
    assert missing_reciprocal[1]["replaces"] is None

    late_with_reciprocal = rows(
        _semantic_item(
            "sem-a", "迟到旧", active=False, reason="superseded_by_newer",
            superseded_by="sem-b",
        ),
        _semantic_item(
            "sem-b", "迟到新", occurred_at="2026-06-02T09:00:00+00:00",
            supersedes="sem-a",
        ),
    )
    assert all(
        item["replaced_by"] is None and item["replaces"] is None
        for item in late_with_reciprocal
    )
    assert all(
        item["relation_note"] == workbench_ui.MEMORY_RELATION_CONFLICT
        for item in late_with_reciprocal
    )

    wrong_time = rows(
        _semantic_item(
            "sem-a", "时间倒置旧", occurred_at="2026-06-02T09:00:00+00:00",
            active=False, reason="superseded", superseded_by="sem-b",
        ),
        _semantic_item(
            "sem-b", "时间倒置新", occurred_at="2026-06-01T09:00:00+00:00",
            supersedes="sem-a",
        ),
    )
    assert all(item["replaced_by"] is None and item["replaces"] is None for item in wrong_time)
    assert all(
        item["relation_note"] == workbench_ui.MEMORY_RELATION_CONFLICT
        for item in wrong_time
    )

    expired = rows(
        _semantic_item(
            "sem-a", "过期旧", active=False, reason="superseded",
            superseded_by="sem-b", valid_until="2026-06-01T00:00:00+00:00",
        ),
        _semantic_item(
            "sem-b", "过期新", occurred_at="2026-06-02T09:00:00+00:00",
            supersedes="sem-a",
        ),
    )
    assert expired[0]["status"] == "已过期"
    assert expired[0]["replaced_by"] is None
    assert expired[0]["relation_note"] == workbench_ui.MEMORY_RELATION_EXPIRED
    assert expired[1]["replaces"] is None

    missing_pointer = rows(_semantic_item(
        "sem-a", "缺指针", active=False, reason="superseded",
    ))
    assert missing_pointer[0]["replaced_by"] is None
    assert missing_pointer[0]["relation_note"] == workbench_ui.MEMORY_RELATION_INCOMPLETE

    missing_identity = rows(
        _memory_item(
            "semantic", "缺标识", memory_id=_UNSET, active=False,
            reason="superseded", superseded_by="sem-b",
        ),
        _semantic_item(
            "sem-b", "目标新", occurred_at="2026-06-02T09:00:00+00:00",
            supersedes="sem-a",
        ),
    )
    assert missing_identity[0]["replaced_by"] is None
    assert missing_identity[0]["relation_note"] == workbench_ui.MEMORY_RELATION_UNVERIFIED
    assert missing_identity[1]["replaces"] is None

    missing_fact_key = rows(
        _memory_item(
            "semantic", "缺键旧", memory_id="sem-a", fact_key=_UNSET,
            active=False, reason="superseded", superseded_by="sem-b",
        ),
        _memory_item(
            "semantic", "缺键新", memory_id="sem-b", fact_key=_UNSET,
            occurred_at="2026-06-02T09:00:00+00:00", supersedes="sem-a",
        ),
    )
    assert all(
        item["replaced_by"] is None and item["replaces"] is None
        for item in missing_fact_key
    )
    assert all(
        item["relation_note"] == workbench_ui.MEMORY_RELATION_UNVERIFIED
        for item in missing_fact_key
    )

    non_semantic_payload = {
        "working": [_memory_item(
            "working", "工作项", active=False, reason="superseded", superseded_by="sem-b",
        )],
        "episodic": [_memory_item(
            "episodic", "情景项", active=False, reason="superseded", superseded_by="sem-b",
        )],
        "semantic": [],
    }
    non_semantic = workbench_ui.memory_sections(
        non_semantic_payload, current_thread="thread-a", now=now,
    )
    for tier in ("working", "episodic"):
        row = non_semantic[tier]["items"][0]
        assert row["replaces"] is None
        assert row["replaced_by"] is None
        assert row["relation_note"] is None


def test_memory_sections_composite_relation_conflicts_are_hidden_on_both_ends():
    now = datetime(2026, 6, 10, tzinfo=timezone.utc)
    items = workbench_ui.memory_sections(
        _composite_relation_payload(), now=now,
    )["semantic"]["items"]
    by_content = {item["content"]: item for item in items}

    hidden_contents = (
        "冲突旧甲", "冲突新甲", "冲突旧乙", "冲突新乙",
        "自指旧", "自指新", "有效却声明被替代", "有效却声明替代",
        "回指循环甲", "回指循环乙", "回指循环丙",
    )
    for content in hidden_contents:
        item = by_content[content]
        assert item["replaces"] is None
        assert item["replaced_by"] is None

    for content in ("冲突新甲", "冲突新乙", "有效却声明被替代", "有效却声明替代"):
        assert by_content[content]["relation_note"] == workbench_ui.MEMORY_RELATION_CONFLICT
    assert by_content["冲突旧甲"]["relation_note"] is None
    assert by_content["冲突旧乙"]["relation_note"] is None
    assert by_content["自指新"]["relation_note"] == workbench_ui.MEMORY_RELATION_UNVERIFIED
    assert by_content["自指旧"]["relation_note"] is None
    for content in ("回指循环甲", "回指循环乙", "回指循环丙"):
        assert by_content[content]["relation_note"] == workbench_ui.MEMORY_RELATION_CYCLE

    assert by_content["合法旧链"]["replaced_by"] == {
        "index": 13, "status": "有效", "mode": "bidirectional",
    }
    assert by_content["合法旧链"]["replaces"] is None
    assert by_content["合法新链"]["replaces"] == {
        "index": 12, "status": "已失效（被新事实替代）", "mode": "bidirectional",
    }
    assert by_content["合法新链"]["replaced_by"] is None
    assert by_content["合法旧链"]["relation_note"] is None
    assert by_content["合法新链"]["relation_note"] is None

    values = "\n".join(str(item) for item in items)
    for hidden in (
        "sem-conflict-a-old", "sem-conflict-a-new",
        "sem-conflict-b-old", "sem-conflict-b-new",
        "sem-self-old", "sem-self-new", "sem-active-old", "sem-active-new",
        "sem-cycle-a", "sem-cycle-b", "sem-cycle-c",
        "sem-legal-old", "sem-legal-new",
        "fact:conflict-a", "fact:conflict-b", "fact:self",
        "fact:active", "fact:cycle", "fact:legal",
    ):
        assert hidden not in values


def test_apptest_memory_relations_from_sqlite_service_and_refresh_identity_isolation(monkeypatch, tmp_path):
    store = SQLiteMemoryStore(tmp_path / "memory-relations.sqlite3")
    service = MemoryService(store)

    def record(thread_id, run_id, occurred_at, content, *, fact_key="preference:response_style",
               kind="preference", valid_until=None):
        service.record_session(
            "owner-a", thread_id, run_id,
            [{"role": "user", "content": "本轮会话已结束。"}],
            occurred_at=occurred_at,
            explicit_facts=[{
                "kind": kind, "fact_key": fact_key, "content": content,
                "confidence": 0.9, "valid_until": valid_until,
            }],
        )

    try:
        record("thread-a", "run-a1", datetime(2026, 6, 1, 9, tzinfo=timezone.utc), "偏好甲")
        record("thread-a", "run-a2", datetime(2026, 6, 2, 9, tzinfo=timezone.utc), "偏好乙")
        record("thread-a", "run-a3", datetime(2026, 6, 3, 9, tzinfo=timezone.utc), "偏好丙")
        record("thread-a", "run-a4", datetime(2026, 6, 5, 9, tzinfo=timezone.utc), "偏好丁")
        record(
            "thread-a", "run-a5", datetime(2026, 6, 4, 9, tzinfo=timezone.utc),
            "偏好迟到记录",
        )
        record(
            "thread-a", "run-a6", datetime(2026, 6, 6, 9, tzinfo=timezone.utc),
            "临时值班负责人是张敏", fact_key="fact:duty_owner", kind="fact",
            valid_until=datetime(2026, 6, 5, 9, tzinfo=timezone.utc),
        )
        payload = service.list_memories("owner-a", include_inactive=True).model_dump(mode="json")
    finally:
        store.close()

    items = workbench_ui.memory_sections(payload)["semantic"]["items"]
    assert [item["content"] for item in items] == [
        "临时值班负责人是张敏", "偏好丁", "偏好迟到记录", "偏好丙", "偏好乙", "偏好甲",
    ]
    assert items[0]["status"] == "已过期" and items[0]["replaced_by"] is None
    assert items[1]["replaces"] == {
        "index": 4, "status": "已失效（被新事实替代）", "mode": "bidirectional",
    }
    assert items[1]["replaced_by"] is None
    assert items[2]["replaced_by"] == {
        "index": 2, "status": "有效", "mode": "unidirectional",
    }
    assert items[2]["replaces"] is None
    assert items[3]["replaced_by"] == {
        "index": 2, "status": "有效", "mode": "bidirectional",
    }
    assert items[3]["replaces"] == {
        "index": 5, "status": "已失效（被新事实替代）", "mode": "bidirectional",
    }
    assert items[4]["replaced_by"] == {
        "index": 4, "status": "已失效（被新事实替代）", "mode": "bidirectional",
    }
    assert items[4]["replaces"] == {
        "index": 6, "status": "已失效（被新事实替代）", "mode": "bidirectional",
    }
    assert items[5]["replaced_by"] == {
        "index": 5, "status": "已失效（被新事实替代）", "mode": "bidirectional",
    }
    assert items[5]["replaces"] is None

    viewer_payload = {
        "working": [], "episodic": [],
        "semantic": [
            _semantic_item(
                "sem-viewer-new", "查阅员新偏好", occurred_at="2026-06-02T09:00:00+00:00",
                supersedes="sem-viewer-old",
            ),
            _semantic_item(
                "sem-viewer-old", "查阅员旧偏好", occurred_at="2026-06-01T09:00:00+00:00",
                active=False, reason="superseded", superseded_by="sem-viewer-new",
            ),
        ],
    }
    runs = {
        "thread-a": [{
            "run_id": "run-a1", "task": {"kind": "overview"}, "report": _report("report-a1"),
        }],
    }
    fake = FakeWorkbenchAPI(
        threads_enabled=True, runs=runs,
        memories={ANALYST_TOKEN: payload, VIEWER_TOKEN: viewer_payload},
    )
    app = _open_app(monkeypatch, fake)
    _enter_token(app, ANALYST_TOKEN)
    assert fake.memory_requests == []

    _click(app, "加载记忆")
    assert len(fake.memory_requests) == 1
    text = _all_text(app)
    assert "语义记忆 1" in text
    assert "替代关系：本行直接替代第 4 条（该条状态：已失效（被新事实替代）；双向关系）。" in text
    assert (
        "替代关系：本行已被第 2 条直接替代（该条状态：有效；"
        "迟到记录单向指向，对方不回指本行）。"
    ) in text
    assert "可见记忆不代表已进入规划器或被模型采纳。" in text
    for raw in payload["semantic"]:
        if isinstance(raw, dict):
            assert raw["memory_id"] not in text
            assert raw["fact_key"] not in text
    assert all(
        item["memory_id"] not in str(items) and item["fact_key"] not in str(items)
        for item in payload["semantic"]
    )

    fake.memories[ANALYST_TOKEN] = {
        "working": [], "episodic": [],
        "semantic": [_semantic_item(
            "sem-refreshed", "刷新后的无关联偏好",
            occurred_at="2026-06-07T09:00:00+00:00",
        )],
    }
    _click(app, "刷新记忆")
    assert len(fake.memory_requests) == 2
    text = _all_text(app)
    assert "刷新后的无关联偏好" in text
    assert "偏好丁" not in text
    assert "替代关系：本行直接替代" not in text
    assert "替代关系：本行已被" not in text

    app.text_input[0].input(VIEWER_TOKEN).run()
    assert not app.exception and not app.error
    assert len(fake.memory_requests) == 2
    text = _all_text(app)
    assert "刷新后的无关联偏好" not in text
    assert "查阅员新偏好" not in text
    assert "加载记忆" in [button.label for button in app.button]

    _click(app, "加载记忆")
    assert len(fake.memory_requests) == 3
    text = _all_text(app)
    assert "查阅员新偏好" in text
    assert "替代关系：本行直接替代第 2 条（该条状态：已失效（被新事实替代）；双向关系）。" in text
    assert "偏好丁" not in text
    _assert_no_memory_writes(fake)


def test_apptest_memory_relation_degradation_is_isolated(monkeypatch):
    hidden_target = "do-not-display-missing-target"
    payload = {
        "working": [], "episodic": [],
        "semantic": [
            _semantic_item(
                "sem-cycle-a", "循环甲", active=False, reason="superseded",
                supersedes="sem-cycle-c", superseded_by="sem-cycle-b",
            ),
            _semantic_item(
                "sem-cycle-b", "循环乙", active=False, reason="superseded",
                supersedes="sem-cycle-a", superseded_by="sem-cycle-c",
            ),
            _semantic_item(
                "sem-cycle-c", "循环丙", active=False, reason="superseded",
                supersedes="sem-cycle-b", superseded_by="sem-cycle-a",
            ),
            _semantic_item(
                "sem-missing", "缺目标记忆", active=False, reason="superseded",
                superseded_by=hidden_target,
            ),
            "not-a-dict",
        ],
    }
    fake = FakeWorkbenchAPI(threads_enabled=False, memories={ANALYST_TOKEN: payload})
    app = _open_app(monkeypatch, fake)
    _enter_token(app, ANALYST_TOKEN)
    _click(app, "加载记忆")

    assert not app.exception
    assert not app.error
    text = _all_text(app)
    assert "循环甲" in text and "缺目标记忆" in text
    assert "替代关系存在循环，已安全隐藏。" in text
    assert "替代关系无法确认，已安全隐藏。" in text
    assert hidden_target not in text
    assert "sem-cycle-a" not in text
    assert "not-a-dict" not in text
    assert len(fake.memory_requests) == 1
    _assert_no_memory_writes(fake)


def test_apptest_composite_memory_relations_hide_both_ends_and_keep_legal_chain(monkeypatch):
    payload = _composite_relation_payload()
    fake = FakeWorkbenchAPI(threads_enabled=False, memories={ANALYST_TOKEN: payload})
    app = _open_app(monkeypatch, fake)
    _enter_token(app, ANALYST_TOKEN)
    _click(app, "加载记忆")

    assert not app.exception
    assert not app.error
    text = _all_text(app)
    for content in (
        "冲突旧甲", "冲突新甲", "冲突旧乙", "冲突新乙",
        "自指旧", "自指新", "有效却声明被替代", "有效却声明替代",
        "回指循环甲", "回指循环乙", "回指循环丙", "合法旧链", "合法新链",
    ):
        assert content in text
    assert text.count("替代关系：本行直接替代") == 1
    assert text.count("替代关系：本行已被") == 1
    assert text.count("双向关系") == 2
    assert (
        "替代关系：本行直接替代第 12 条（该条状态：已失效（被新事实替代）；双向关系）。"
    ) in text
    assert (
        "替代关系：本行已被第 13 条直接替代（该条状态：有效；双向关系）。"
    ) in text
    assert text.count(workbench_ui.MEMORY_RELATION_CONFLICT) == 4
    assert text.count(workbench_ui.MEMORY_RELATION_UNVERIFIED) == 1
    assert text.count(workbench_ui.MEMORY_RELATION_CYCLE) == 3
    for hidden in (
        "sem-conflict-a-old", "sem-conflict-a-new",
        "sem-conflict-b-old", "sem-conflict-b-new",
        "sem-self-old", "sem-self-new", "sem-active-old", "sem-active-new",
        "sem-cycle-a", "sem-cycle-b", "sem-cycle-c",
        "sem-legal-old", "sem-legal-new",
        "fact:conflict-a", "fact:conflict-b", "fact:self",
        "fact:active", "fact:cycle", "fact:legal",
        HIDDEN_MEMORY_ID, HIDDEN_FACT_KEY, HIDDEN_SUPERSEDES, HIDDEN_SUPERSEDED_BY,
    ):
        assert hidden not in text
    assert len(fake.memory_requests) == 1
    _assert_no_memory_writes(fake)
