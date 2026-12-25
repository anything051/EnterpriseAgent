"""EA-016: replay-after-delete characterization on temporary synthetic SQLite files.

These tests pin the observed behavior first recorded at base
acf9a267dc3500ab4c9e306885a14671a154266e and revalidated on EA-016F base
2bc3e0f3d63b0c36ddc2f0c3f7046f34e68c6776. They are investigation evidence, not
desired semantics: where replay currently recreates deleted content under a new
ID, the assertions describe that defect and must be updated when the separate fix
lands.
"""

from contextlib import contextmanager
from datetime import datetime, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from enterprise_rag.apps.enterprise_agent.api import create_enterprise_app
from enterprise_rag.apps.enterprise_agent.contracts import AgentReport, TaskInput
from enterprise_rag.apps.enterprise_agent.memory import MemoryService, SQLiteMemoryStore
from enterprise_rag.config import Settings


OWNER_A = "synthetic-delete-replay-owner-alpha"
OWNER_B = "synthetic-delete-replay-owner-beta"
THREAD = "thread-delete-replay"
RUN = "run-delete-replay"
NEW_RUN = "run-delete-replay-explicit-supply"
T0 = datetime(2026, 6, 1, 9, tzinfo=timezone.utc)
CLOCK_NOW = datetime(2026, 6, 2, 9, tzinfo=timezone.utc)

ANALYST_TOKEN = "memory-delete-replay-analyst-fixture-token-0001"
VIEWER_TOKEN = "memory-delete-replay-viewer-fixture-token-00001"
QUESTION_A = "我叫 Alice。请记住：以后回答风格是简洁。"
QUESTION_B = "我叫 Bob。请记住：以后回答风格是详细。"
TARGET_KEY = "preference:response_style"
CONTROL_KEY = "identity:name"
TARGET_CONTENT = "以后回答风格是简洁"
CONTROL_CONTENT = "Alice"
SUMMARY_CONTENT = "1条消息；用户：我叫 Alice。请记住：以后回答风格是简洁。"
TARGET_QUERY = "回答风格是什么？"


class _FixedClockMeta(type):
    def __instancecheck__(cls, instance):
        return isinstance(instance, datetime)

    def __subclasscheck__(cls, subclass):
        return issubclass(subclass, datetime)


class _FixedClock(metaclass=_FixedClockMeta):
    @classmethod
    def now(cls, tz=None):
        return CLOCK_NOW.astimezone(tz) if tz is not None else CLOCK_NOW.replace(tzinfo=None)

    @classmethod
    def fromisoformat(cls, value):
        return datetime.fromisoformat(value)


@pytest.fixture
def fixed_memory_clock(monkeypatch):
    import enterprise_rag.apps.enterprise_agent.memory.service as memory_service_module

    monkeypatch.setattr(memory_service_module, "datetime", _FixedClock)
    return CLOCK_NOW


def _as_utc(value) -> datetime:
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return value.astimezone(timezone.utc)


def _memory_app(db_path):
    settings = Settings(
        _env_file=None,
        database_url="postgresql://unused",
        app_id="memory-delete-replay-test",
        collection_tokens={"operator": ANALYST_TOKEN},
        chat_provider="ollama",
        chat_model="unused",
        embedding_provider="ollama",
        embedding_model="unused",
        embedding_revision="a" * 64,
        embedding_dimension=3,
    )
    return create_enterprise_app(
        settings,
        object(),
        tools=object(),
        planner=lambda *_: None,
        analyst_token=ANALYST_TOKEN,
        viewer_token=VIEWER_TOKEN,
        enable_sessions=False,
        include_policy=False,
        memory_db_path=db_path,
    )


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _post_session(client: TestClient, token: str, *, run_id: str = RUN, content: str = QUESTION_A) -> dict:
    response = client.post(
        "/agent/memories/sessions",
        headers=_headers(token),
        json={
            "thread_id": THREAD,
            "run_id": run_id,
            "occurred_at": T0.isoformat(),
            "messages": [{"role": "user", "content": content}],
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def _by_key(payload: dict, key: str) -> dict:
    return next(item for item in payload["semantic"] if item["fact_key"] == key)


def _layer_state(client: TestClient, token: str) -> dict:
    response = client.get(
        "/agent/memories", headers=_headers(token), params={"include_inactive": "true"},
    )
    assert response.status_code == 200, response.text
    listed = response.json()
    return {
        "episodic": tuple(sorted(
            (
                item["memory_id"],
                item["content"],
                item["source"],
                _as_utc(item["created_at"]),
                _as_utc(item["occurred_at"]),
            )
            for item in listed["episodic"]
        )),
        "semantic": tuple(sorted(
            (
                (
                    item["memory_id"],
                    item["fact_key"],
                    item["content"],
                    item["source"],
                    _as_utc(item["created_at"]),
                    _as_utc(item["occurred_at"]),
                    item["active"],
                )
                for item in listed["semantic"]
            ),
            key=lambda row: (row[1], row[0]),
        )),
    }


def _context(client: TestClient, token: str, query: str) -> list[dict]:
    response = client.get(
        "/agent/memories/context", headers=_headers(token), params={"query": query},
    )
    assert response.status_code == 200, response.text
    return response.json()["items"]


def _context_by_tier(items) -> dict[str, tuple[str, str, str]]:
    observed = {}
    for item in items:
        if isinstance(item, dict):
            tier, memory_id = item["tier"], item["memory_id"]
            source, content = item["source"], item["content"]
        else:
            tier, memory_id = item.tier, item.memory_id
            source, content = item.source, item.content
        assert tier not in observed
        observed[tier] = (memory_id, source, content)
    return observed


def _api_context_state(client: TestClient, token: str, query: str) -> dict[str, tuple[str, str, str]]:
    return _context_by_tier(_context(client, token, query))


def _resume_context_state(memory_service: MemoryService, owner: str, query: str) -> dict[str, tuple[str, str, str]]:
    return _context_by_tier(memory_service.context(owner, query).items)


def _semantic_row(state: dict, key: str):
    return next(row for row in state["semantic"] if row[1] == key)


def _delete(client: TestClient, token: str, memory_id: str) -> None:
    response = client.delete(f"/agent/memories/{memory_id}", headers=_headers(token))
    assert response.status_code == 204, response.text


def test_api_replay_after_deleting_fact_only_keeps_summary_then_rebuilds_fact(
    tmp_path, fixed_memory_clock,
):
    db_path = tmp_path / "api-delete-fact.sqlite3"
    with TestClient(_memory_app(db_path)) as client:
        _post_session(client, VIEWER_TOKEN, content=QUESTION_B)
        _post_session(client, ANALYST_TOKEN)

        before = _layer_state(client, ANALYST_TOKEN)
        episodic_id = before["episodic"][0][0]
        target_id = _semantic_row(before, TARGET_KEY)[0]
        control_id = _semantic_row(before, CONTROL_KEY)[0]
        episodic_source = f"thread:{THREAD}/run:{RUN}/episodic:{episodic_id}"
        target_source = f"thread:{THREAD}/run:{RUN}/semantic:{target_id}"
        control_source = f"thread:{THREAD}/run:{RUN}/semantic:{control_id}"
        expected_episodic = (
            episodic_id, SUMMARY_CONTENT, episodic_source, CLOCK_NOW, T0,
        )
        expected_target = (
            target_id, TARGET_KEY, TARGET_CONTENT, target_source, CLOCK_NOW, T0, True,
        )
        expected_control = (
            control_id, CONTROL_KEY, CONTROL_CONTENT, control_source, CLOCK_NOW, T0, True,
        )
        assert before == {
            "episodic": (expected_episodic,),
            "semantic": (expected_control, expected_target),
        }
        assert _api_context_state(client, ANALYST_TOKEN, TARGET_QUERY) == {
            "semantic": (target_id, target_source, TARGET_CONTENT),
            "episodic": (episodic_id, episodic_source, SUMMARY_CONTENT),
        }
        other_owner_before = (
            _layer_state(client, VIEWER_TOKEN),
            _api_context_state(client, VIEWER_TOKEN, TARGET_QUERY),
        )

        _delete(client, ANALYST_TOKEN, target_id)

    with TestClient(_memory_app(db_path)) as client:
        reopened = _layer_state(client, ANALYST_TOKEN)
        assert reopened == {
            "episodic": (expected_episodic,),
            "semantic": (expected_control,),
        }
        assert target_id not in {row[0] for row in reopened["semantic"]}
        assert _api_context_state(client, ANALYST_TOKEN, TARGET_QUERY) == {
            "episodic": (episodic_id, episodic_source, SUMMARY_CONTENT),
        }

        first = _post_session(client, ANALYST_TOKEN)
        second = _post_session(client, ANALYST_TOKEN)
        rebuilt_target_id = _by_key(first, TARGET_KEY)["memory_id"]
        rebuilt_target_source = f"thread:{THREAD}/run:{RUN}/semantic:{rebuilt_target_id}"
        assert rebuilt_target_id != target_id
        assert _by_key(second, TARGET_KEY)["memory_id"] == rebuilt_target_id
        assert first["episodic"]["memory_id"] == episodic_id
        assert second["episodic"]["memory_id"] == episodic_id
        assert _by_key(first, CONTROL_KEY)["memory_id"] == control_id
        assert _by_key(second, CONTROL_KEY)["memory_id"] == control_id

        expected_rebuilt_target = (
            rebuilt_target_id, TARGET_KEY, TARGET_CONTENT,
            rebuilt_target_source, CLOCK_NOW, T0, True,
        )
        after_replay = _layer_state(client, ANALYST_TOKEN)
        assert after_replay == {
            "episodic": (expected_episodic,),
            "semantic": (expected_control, expected_rebuilt_target),
        }
        assert target_id not in {row[0] for row in after_replay["semantic"]}

        assert _api_context_state(client, ANALYST_TOKEN, TARGET_QUERY) == {
            "semantic": (rebuilt_target_id, rebuilt_target_source, TARGET_CONTENT),
            "episodic": (episodic_id, episodic_source, SUMMARY_CONTENT),
        }

        assert (
            _layer_state(client, VIEWER_TOKEN),
            _api_context_state(client, VIEWER_TOKEN, TARGET_QUERY),
        ) == other_owner_before


def test_api_replay_after_deleting_summary_and_fact_rebuilds_both_layers(
    tmp_path, fixed_memory_clock,
):
    db_path = tmp_path / "api-delete-summary-fact.sqlite3"
    with TestClient(_memory_app(db_path)) as client:
        _post_session(client, VIEWER_TOKEN, content=QUESTION_B)
        _post_session(client, ANALYST_TOKEN)

        before = _layer_state(client, ANALYST_TOKEN)
        episodic_id = before["episodic"][0][0]
        target_id = _semantic_row(before, TARGET_KEY)[0]
        control_id = _semantic_row(before, CONTROL_KEY)[0]
        episodic_source = f"thread:{THREAD}/run:{RUN}/episodic:{episodic_id}"
        target_source = f"thread:{THREAD}/run:{RUN}/semantic:{target_id}"
        control_source = f"thread:{THREAD}/run:{RUN}/semantic:{control_id}"
        expected_episodic = (
            episodic_id, SUMMARY_CONTENT, episodic_source, CLOCK_NOW, T0,
        )
        expected_target = (
            target_id, TARGET_KEY, TARGET_CONTENT, target_source, CLOCK_NOW, T0, True,
        )
        expected_control = (
            control_id, CONTROL_KEY, CONTROL_CONTENT, control_source, CLOCK_NOW, T0, True,
        )
        assert before == {
            "episodic": (expected_episodic,),
            "semantic": (expected_control, expected_target),
        }
        assert _api_context_state(client, ANALYST_TOKEN, TARGET_QUERY) == {
            "semantic": (target_id, target_source, TARGET_CONTENT),
            "episodic": (episodic_id, episodic_source, SUMMARY_CONTENT),
        }
        other_owner_before = (
            _layer_state(client, VIEWER_TOKEN),
            _api_context_state(client, VIEWER_TOKEN, TARGET_QUERY),
        )

        _delete(client, ANALYST_TOKEN, target_id)
        _delete(client, ANALYST_TOKEN, episodic_id)

    with TestClient(_memory_app(db_path)) as client:
        reopened = _layer_state(client, ANALYST_TOKEN)
        assert reopened == {"episodic": (), "semantic": (expected_control,)}
        assert _api_context_state(client, ANALYST_TOKEN, TARGET_QUERY) == {}
        assert _api_context_state(client, ANALYST_TOKEN, "消息摘要") == {}
        assert _api_context_state(client, ANALYST_TOKEN, "Alice") == {
            "semantic": (control_id, control_source, CONTROL_CONTENT),
        }

        first = _post_session(client, ANALYST_TOKEN)
        second = _post_session(client, ANALYST_TOKEN)
        rebuilt_episodic_id = first["episodic"]["memory_id"]
        rebuilt_target_id = _by_key(first, TARGET_KEY)["memory_id"]
        rebuilt_episodic_source = (
            f"thread:{THREAD}/run:{RUN}/episodic:{rebuilt_episodic_id}"
        )
        rebuilt_target_source = f"thread:{THREAD}/run:{RUN}/semantic:{rebuilt_target_id}"
        assert rebuilt_episodic_id != episodic_id
        assert rebuilt_target_id != target_id
        assert second["episodic"]["memory_id"] == rebuilt_episodic_id
        assert _by_key(second, TARGET_KEY)["memory_id"] == rebuilt_target_id
        assert _by_key(first, CONTROL_KEY)["memory_id"] == control_id
        assert _by_key(second, CONTROL_KEY)["memory_id"] == control_id

        expected_rebuilt_episodic = (
            rebuilt_episodic_id, SUMMARY_CONTENT, rebuilt_episodic_source, CLOCK_NOW, T0,
        )
        expected_rebuilt_target = (
            rebuilt_target_id, TARGET_KEY, TARGET_CONTENT,
            rebuilt_target_source, CLOCK_NOW, T0, True,
        )
        after_replay = _layer_state(client, ANALYST_TOKEN)
        assert after_replay == {
            "episodic": (expected_rebuilt_episodic,),
            "semantic": (expected_control, expected_rebuilt_target),
        }
        assert episodic_id not in {row[0] for row in after_replay["episodic"]}
        assert target_id not in {row[0] for row in after_replay["semantic"]}

        assert _api_context_state(client, ANALYST_TOKEN, TARGET_QUERY) == {
            "semantic": (rebuilt_target_id, rebuilt_target_source, TARGET_CONTENT),
            "episodic": (
                rebuilt_episodic_id, rebuilt_episodic_source, SUMMARY_CONTENT,
            ),
        }

        assert (
            _layer_state(client, VIEWER_TOKEN),
            _api_context_state(client, VIEWER_TOKEN, TARGET_QUERY),
        ) == other_owner_before


def test_explicit_new_run_resupply_is_not_old_run_replay(tmp_path, fixed_memory_clock):
    db_path = tmp_path / "api-explicit-new-run.sqlite3"
    with TestClient(_memory_app(db_path)) as client:
        created = _post_session(client, ANALYST_TOKEN)
        episodic_id = created["episodic"]["memory_id"]
        target_id = _by_key(created, TARGET_KEY)["memory_id"]
        control_id = _by_key(created, CONTROL_KEY)["memory_id"]
        _delete(client, ANALYST_TOKEN, target_id)
        _delete(client, ANALYST_TOKEN, episodic_id)

    with TestClient(_memory_app(db_path)) as client:
        supplied = _post_session(client, ANALYST_TOKEN, run_id=NEW_RUN)
        supplied_episodic_id = supplied["episodic"]["memory_id"]
        supplied_target_id = _by_key(supplied, TARGET_KEY)["memory_id"]
        supplied_control_id = _by_key(supplied, CONTROL_KEY)["memory_id"]
        supplied_episodic_source = (
            f"thread:{THREAD}/run:{NEW_RUN}/episodic:{supplied_episodic_id}"
        )
        supplied_target_source = (
            f"thread:{THREAD}/run:{NEW_RUN}/semantic:{supplied_target_id}"
        )
        control_source = f"thread:{THREAD}/run:{RUN}/semantic:{control_id}"
        assert supplied["episodic"]["run_id"] == NEW_RUN
        assert supplied_episodic_id != episodic_id
        assert supplied_target_id != target_id
        assert _by_key(supplied, TARGET_KEY)["content"] == TARGET_CONTENT
        assert supplied_control_id == control_id
        assert _by_key(supplied, CONTROL_KEY)["content"] == CONTROL_CONTENT
        assert _layer_state(client, ANALYST_TOKEN) == {
            "episodic": ((
                supplied_episodic_id, SUMMARY_CONTENT, supplied_episodic_source,
                CLOCK_NOW, T0,
            ),),
            "semantic": (
                (
                    control_id, CONTROL_KEY, CONTROL_CONTENT, control_source,
                    CLOCK_NOW, T0, True,
                ),
                (
                    supplied_target_id, TARGET_KEY, TARGET_CONTENT,
                    supplied_target_source, CLOCK_NOW, T0, True,
                ),
            ),
        }
        assert _api_context_state(client, ANALYST_TOKEN, TARGET_QUERY) == {
            "semantic": (supplied_target_id, supplied_target_source, TARGET_CONTENT),
            "episodic": (
                supplied_episodic_id, supplied_episodic_source, SUMMARY_CONTENT,
            ),
        }


def _report() -> AgentReport:
    return AgentReport(
        task_id=uuid4(), status="completed", stop_reason="done", sections=[], evidence=[],
        missing_tools=[], audit=[], model_calls=0, dropped_calls=0, elapsed_ms=0.0,
        input_tokens=None, output_tokens=None,
    )


class _FakeSessionStore:
    """Synthetic SessionStore double: only the completed-report resume branch."""

    def __init__(self, row: dict):
        self.row = row
        self.prepare_calls = 0

    @contextmanager
    def lock_run(self, owner, role, thread):
        yield object()

    def prepare(self, conn, thread, run, task, retry=True):
        self.prepare_calls += 1
        return dict(self.row)

    def save_report(self, conn, thread, run, report):
        raise AssertionError("completed report must not be regenerated")

    def checkpointer(self, conn):
        raise AssertionError("completed report must not rebuild the graph")


def _resume_row(thread, run, question: str) -> dict:
    report = _report().model_copy(update={"task_id": run})
    task = TaskInput(kind="sales", question=question)
    return {
        "run_id": run,
        "task": task.model_dump(mode="json"),
        "started_at": T0,
        "report": report.model_dump(mode="json"),
        "state_version": 1,
        "retry_enabled": True,
    }


def _open_memory(path):
    store = SQLiteMemoryStore(path)
    return store, MemoryService(store)


def _session_service(memory_service: MemoryService, row: dict):
    from enterprise_rag.apps.enterprise_agent.agents.sessions import SessionService

    return SessionService(_FakeSessionStore(row), object(), object(), memory_service=memory_service)


def _owner_snapshot(store: SQLiteMemoryStore, owner: str) -> dict:
    episodic = store.list_episodic(owner)
    semantic = store.list_semantic(owner, include_inactive=True, now=CLOCK_NOW)
    return {
        "episodic": tuple(sorted(
            (
                item.memory_id,
                item.content,
                item.source,
                item.created_at,
                item.occurred_at,
            )
            for item in episodic
        )),
        "semantic": tuple(sorted(
            (
                (
                    item.memory_id,
                    item.fact_key,
                    item.content,
                    item.source,
                    item.created_at,
                    item.occurred_at,
                    item.active,
                )
                for item in semantic
            ),
            key=lambda row: (row[1], row[0]),
        )),
    }


def test_resume_replay_after_deleting_fact_only_keeps_summary_without_rebuild(
    tmp_path, fixed_memory_clock,
):
    pytest.importorskip("langgraph.graph")
    thread, run = uuid4(), uuid4()
    row_a = _resume_row(thread, run, QUESTION_A)
    row_b = _resume_row(thread, run, QUESTION_B)
    assert row_a["started_at"] == T0
    db_path = tmp_path / "resume-delete-fact.sqlite3"

    store, memory_service = _open_memory(db_path)
    try:
        _session_service(memory_service, row_a).resume(OWNER_A, "analyst", thread, run)
        _session_service(memory_service, row_b).resume(OWNER_B, "analyst", thread, run)

        before = _owner_snapshot(store, OWNER_A)
        episodic_id = before["episodic"][0][0]
        target_id = _semantic_row(before, TARGET_KEY)[0]
        control_id = _semantic_row(before, CONTROL_KEY)[0]
        episodic_source = f"thread:{thread}/run:{run}/episodic:{episodic_id}"
        target_source = f"thread:{thread}/run:{run}/semantic:{target_id}"
        control_source = f"thread:{thread}/run:{run}/semantic:{control_id}"
        expected_episodic = (
            episodic_id, SUMMARY_CONTENT, episodic_source, CLOCK_NOW, CLOCK_NOW,
        )
        expected_target = (
            target_id, TARGET_KEY, TARGET_CONTENT, target_source,
            CLOCK_NOW, CLOCK_NOW, True,
        )
        expected_control = (
            control_id, CONTROL_KEY, CONTROL_CONTENT, control_source,
            CLOCK_NOW, CLOCK_NOW, True,
        )
        assert before == {
            "episodic": (expected_episodic,),
            "semantic": (expected_control, expected_target),
        }
        assert _resume_context_state(memory_service, OWNER_A, TARGET_QUERY) == {
            "semantic": (target_id, target_source, TARGET_CONTENT),
            "episodic": (episodic_id, episodic_source, SUMMARY_CONTENT),
        }
        other_owner_before = (
            _owner_snapshot(store, OWNER_B),
            _resume_context_state(memory_service, OWNER_B, TARGET_QUERY),
        )

        assert memory_service.delete(OWNER_A, target_id) is True
        after_delete = _owner_snapshot(store, OWNER_A)
        assert after_delete == {
            "episodic": (expected_episodic,),
            "semantic": (expected_control,),
        }
    finally:
        store.close()

    store, memory_service = _open_memory(db_path)
    try:
        reopened = _owner_snapshot(store, OWNER_A)
        assert reopened == {
            "episodic": (expected_episodic,),
            "semantic": (expected_control,),
        }
        assert target_id not in {row[0] for row in reopened["semantic"]}
        assert _resume_context_state(memory_service, OWNER_A, TARGET_QUERY) == {
            "episodic": (episodic_id, episodic_source, SUMMARY_CONTENT),
        }

        service = _session_service(memory_service, row_a)
        service.resume(OWNER_A, "analyst", thread, run)
        after_first = _owner_snapshot(store, OWNER_A)
        service.resume(OWNER_A, "analyst", thread, run)
        after_replay = _owner_snapshot(store, OWNER_A)
        assert after_first == after_replay == reopened
        assert _resume_context_state(memory_service, OWNER_A, TARGET_QUERY) == {
            "episodic": (episodic_id, episodic_source, SUMMARY_CONTENT),
        }

        assert (
            _owner_snapshot(store, OWNER_B),
            _resume_context_state(memory_service, OWNER_B, TARGET_QUERY),
        ) == other_owner_before
    finally:
        store.close()


def test_resume_replay_after_deleting_summary_and_fact_rebuilds_both_layers(
    tmp_path, fixed_memory_clock,
):
    pytest.importorskip("langgraph.graph")
    thread, run = uuid4(), uuid4()
    row_a = _resume_row(thread, run, QUESTION_A)
    row_b = _resume_row(thread, run, QUESTION_B)
    assert row_a["started_at"] == T0
    db_path = tmp_path / "resume-delete-summary-fact.sqlite3"

    store, memory_service = _open_memory(db_path)
    try:
        _session_service(memory_service, row_a).resume(OWNER_A, "analyst", thread, run)
        _session_service(memory_service, row_b).resume(OWNER_B, "analyst", thread, run)

        before = _owner_snapshot(store, OWNER_A)
        episodic_id = before["episodic"][0][0]
        target_id = _semantic_row(before, TARGET_KEY)[0]
        control_id = _semantic_row(before, CONTROL_KEY)[0]
        episodic_source = f"thread:{thread}/run:{run}/episodic:{episodic_id}"
        target_source = f"thread:{thread}/run:{run}/semantic:{target_id}"
        control_source = f"thread:{thread}/run:{run}/semantic:{control_id}"
        expected_episodic = (
            episodic_id, SUMMARY_CONTENT, episodic_source, CLOCK_NOW, CLOCK_NOW,
        )
        expected_target = (
            target_id, TARGET_KEY, TARGET_CONTENT, target_source,
            CLOCK_NOW, CLOCK_NOW, True,
        )
        expected_control = (
            control_id, CONTROL_KEY, CONTROL_CONTENT, control_source,
            CLOCK_NOW, CLOCK_NOW, True,
        )
        assert before == {
            "episodic": (expected_episodic,),
            "semantic": (expected_control, expected_target),
        }
        assert _resume_context_state(memory_service, OWNER_A, TARGET_QUERY) == {
            "semantic": (target_id, target_source, TARGET_CONTENT),
            "episodic": (episodic_id, episodic_source, SUMMARY_CONTENT),
        }
        other_owner_before = (
            _owner_snapshot(store, OWNER_B),
            _resume_context_state(memory_service, OWNER_B, TARGET_QUERY),
        )

        assert memory_service.delete(OWNER_A, target_id) is True
        assert memory_service.delete(OWNER_A, episodic_id) is True
        after_delete = _owner_snapshot(store, OWNER_A)
        assert after_delete == {"episodic": (), "semantic": (expected_control,)}
    finally:
        store.close()

    store, memory_service = _open_memory(db_path)
    try:
        reopened = _owner_snapshot(store, OWNER_A)
        assert reopened == {"episodic": (), "semantic": (expected_control,)}
        assert _resume_context_state(memory_service, OWNER_A, TARGET_QUERY) == {}
        assert _resume_context_state(memory_service, OWNER_A, "消息摘要") == {}
        assert _resume_context_state(memory_service, OWNER_A, "Alice") == {
            "semantic": (control_id, control_source, CONTROL_CONTENT),
        }

        service = _session_service(memory_service, row_a)
        service.resume(OWNER_A, "analyst", thread, run)
        first = _owner_snapshot(store, OWNER_A)
        service.resume(OWNER_A, "analyst", thread, run)
        second = _owner_snapshot(store, OWNER_A)

        rebuilt_episodic_id = first["episodic"][0][0]
        rebuilt_target_id = _semantic_row(first, TARGET_KEY)[0]
        rebuilt_episodic_source = (
            f"thread:{thread}/run:{run}/episodic:{rebuilt_episodic_id}"
        )
        rebuilt_target_source = f"thread:{thread}/run:{run}/semantic:{rebuilt_target_id}"
        assert rebuilt_episodic_id != episodic_id
        assert rebuilt_target_id != target_id
        assert second == first
        expected_rebuilt_episodic = (
            rebuilt_episodic_id, SUMMARY_CONTENT, rebuilt_episodic_source,
            CLOCK_NOW, CLOCK_NOW,
        )
        expected_rebuilt_target = (
            rebuilt_target_id, TARGET_KEY, TARGET_CONTENT,
            rebuilt_target_source, CLOCK_NOW, CLOCK_NOW, True,
        )
        assert second == {
            "episodic": (expected_rebuilt_episodic,),
            "semantic": (expected_control, expected_rebuilt_target),
        }
        assert episodic_id not in {row[0] for row in second["episodic"]}
        assert target_id not in {row[0] for row in second["semantic"]}
        assert _resume_context_state(memory_service, OWNER_A, TARGET_QUERY) == {
            "semantic": (rebuilt_target_id, rebuilt_target_source, TARGET_CONTENT),
            "episodic": (
                rebuilt_episodic_id, rebuilt_episodic_source, SUMMARY_CONTENT,
            ),
        }

        assert (
            _owner_snapshot(store, OWNER_B),
            _resume_context_state(memory_service, OWNER_B, TARGET_QUERY),
        ) == other_owner_before
    finally:
        store.close()
