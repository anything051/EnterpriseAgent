"""EA-016: replay-after-delete characterization on temporary synthetic SQLite files.

These tests pin the observed behavior at base acf9a267dc3500ab4c9e306885a14671a154266e.
They are investigation evidence, not desired semantics: where replay currently
recreates deleted content under a new ID, the assertions describe that defect and
must be updated when the separate fix lands.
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
T1 = datetime(2026, 6, 2, 9, tzinfo=timezone.utc)

ANALYST_TOKEN = "memory-delete-replay-analyst-fixture-token-0001"
VIEWER_TOKEN = "memory-delete-replay-viewer-fixture-token-00001"
QUESTION_A = "我叫 Alice。请记住：以后回答风格是简洁。"
QUESTION_B = "我叫 Bob。请记住：以后回答风格是详细。"
TARGET_KEY = "preference:response_style"
CONTROL_KEY = "identity:name"
TARGET_CONTENT = "以后回答风格是简洁"
CONTROL_CONTENT = "Alice"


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
        "episodic": [
            (item["memory_id"], item["content"], item["source"]) for item in listed["episodic"]
        ],
        "semantic": [
            (item["memory_id"], item["fact_key"], item["content"], item["source"])
            for item in listed["semantic"]
        ],
    }


def _context(client: TestClient, token: str, query: str) -> list[dict]:
    response = client.get(
        "/agent/memories/context", headers=_headers(token), params={"query": query},
    )
    assert response.status_code == 200, response.text
    return response.json()["items"]


def _delete(client: TestClient, token: str, memory_id: str) -> None:
    response = client.delete(f"/agent/memories/{memory_id}", headers=_headers(token))
    assert response.status_code == 204, response.text


def test_api_replay_after_deleting_fact_only_keeps_summary_then_rebuilds_fact(tmp_path):
    db_path = tmp_path / "api-delete-fact.sqlite3"
    with TestClient(_memory_app(db_path)) as client:
        _post_session(client, VIEWER_TOKEN, content=QUESTION_B)
        created = _post_session(client, ANALYST_TOKEN)
        episodic_id = created["episodic"]["memory_id"]
        target_id = _by_key(created, TARGET_KEY)["memory_id"]
        control_id = _by_key(created, CONTROL_KEY)["memory_id"]
        other_owner_before = _layer_state(client, VIEWER_TOKEN)

        _delete(client, ANALYST_TOKEN, target_id)
        after_delete = _layer_state(client, ANALYST_TOKEN)
        assert after_delete["episodic"] == [
            (
                episodic_id,
                "1条消息；用户：我叫 Alice。请记住：以后回答风格是简洁。",
                f"thread:{THREAD}/run:{RUN}/episodic:{episodic_id}",
            ),
        ]
        assert after_delete["semantic"] == [
            (
                control_id,
                CONTROL_KEY,
                CONTROL_CONTENT,
                f"thread:{THREAD}/run:{RUN}/semantic:{control_id}",
            ),
        ]

    with TestClient(_memory_app(db_path)) as client:
        reopened = _layer_state(client, ANALYST_TOKEN)
        assert reopened == after_delete
        assert target_id not in {row[0] for row in reopened["semantic"]}

        context_after_delete = _context(client, ANALYST_TOKEN, "回答风格是什么？")
        assert [item["tier"] for item in context_after_delete] == ["episodic"]
        assert context_after_delete[0]["memory_id"] == episodic_id
        assert "简洁" in context_after_delete[0]["content"]
        assert context_after_delete[0]["source"] == f"thread:{THREAD}/run:{RUN}/episodic:{episodic_id}"

        first = _post_session(client, ANALYST_TOKEN)
        second = _post_session(client, ANALYST_TOKEN)
        rebuilt_target_id = _by_key(first, TARGET_KEY)["memory_id"]
        assert rebuilt_target_id != target_id
        assert _by_key(second, TARGET_KEY)["memory_id"] == rebuilt_target_id
        assert first["episodic"]["memory_id"] == episodic_id
        assert second["episodic"]["memory_id"] == episodic_id
        assert _by_key(first, CONTROL_KEY)["memory_id"] == control_id
        assert _by_key(second, CONTROL_KEY)["memory_id"] == control_id

        after_replay = _layer_state(client, ANALYST_TOKEN)
        assert [row[0] for row in after_replay["episodic"]] == [episodic_id]
        assert {row[0] for row in after_replay["semantic"]} == {control_id, rebuilt_target_id}
        assert target_id not in {row[0] for row in after_replay["semantic"]}

        context_after_replay = _context(client, ANALYST_TOKEN, "回答风格是什么？")
        by_tier = {item["tier"]: item for item in context_after_replay}
        assert set(by_tier) == {"semantic", "episodic"}
        assert by_tier["semantic"]["memory_id"] == rebuilt_target_id
        assert by_tier["semantic"]["content"] == TARGET_CONTENT
        assert by_tier["semantic"]["source"] == (
            f"thread:{THREAD}/run:{RUN}/semantic:{rebuilt_target_id}"
        )
        assert by_tier["episodic"]["memory_id"] == episodic_id

        assert _layer_state(client, VIEWER_TOKEN) == other_owner_before


def test_api_replay_after_deleting_summary_and_fact_rebuilds_both_layers(tmp_path):
    db_path = tmp_path / "api-delete-summary-fact.sqlite3"
    with TestClient(_memory_app(db_path)) as client:
        _post_session(client, VIEWER_TOKEN, content=QUESTION_B)
        created = _post_session(client, ANALYST_TOKEN)
        episodic_id = created["episodic"]["memory_id"]
        target_id = _by_key(created, TARGET_KEY)["memory_id"]
        control_id = _by_key(created, CONTROL_KEY)["memory_id"]
        other_owner_before = _layer_state(client, VIEWER_TOKEN)

        _delete(client, ANALYST_TOKEN, target_id)
        _delete(client, ANALYST_TOKEN, episodic_id)
        after_delete = _layer_state(client, ANALYST_TOKEN)
        assert after_delete["episodic"] == []
        assert [row[0] for row in after_delete["semantic"]] == [control_id]

    with TestClient(_memory_app(db_path)) as client:
        assert _layer_state(client, ANALYST_TOKEN) == after_delete
        assert _context(client, ANALYST_TOKEN, "回答风格是什么？") == []
        assert _context(client, ANALYST_TOKEN, "消息摘要") == []
        control_context = _context(client, ANALYST_TOKEN, "Alice")
        assert [item["memory_id"] for item in control_context] == [control_id]
        assert control_context[0]["tier"] == "semantic"

        first = _post_session(client, ANALYST_TOKEN)
        second = _post_session(client, ANALYST_TOKEN)
        rebuilt_episodic_id = first["episodic"]["memory_id"]
        rebuilt_target_id = _by_key(first, TARGET_KEY)["memory_id"]
        assert rebuilt_episodic_id != episodic_id
        assert rebuilt_target_id != target_id
        assert second["episodic"]["memory_id"] == rebuilt_episodic_id
        assert _by_key(second, TARGET_KEY)["memory_id"] == rebuilt_target_id
        assert _by_key(first, CONTROL_KEY)["memory_id"] == control_id
        assert _by_key(second, CONTROL_KEY)["memory_id"] == control_id

        after_replay = _layer_state(client, ANALYST_TOKEN)
        assert [row[0] for row in after_replay["episodic"]] == [rebuilt_episodic_id]
        assert {row[0] for row in after_replay["semantic"]} == {control_id, rebuilt_target_id}
        assert episodic_id not in {row[0] for row in after_replay["episodic"]}
        assert target_id not in {row[0] for row in after_replay["semantic"]}

        style_context = _context(client, ANALYST_TOKEN, "回答风格是什么？")
        by_tier = {item["tier"]: item for item in style_context}
        assert set(by_tier) == {"semantic", "episodic"}
        assert by_tier["semantic"]["memory_id"] == rebuilt_target_id
        assert by_tier["semantic"]["content"] == TARGET_CONTENT
        assert by_tier["semantic"]["source"] == (
            f"thread:{THREAD}/run:{RUN}/semantic:{rebuilt_target_id}"
        )
        assert by_tier["episodic"]["memory_id"] == rebuilt_episodic_id
        assert "简洁" in by_tier["episodic"]["content"]
        assert by_tier["episodic"]["source"] == (
            f"thread:{THREAD}/run:{RUN}/episodic:{rebuilt_episodic_id}"
        )

        assert _layer_state(client, VIEWER_TOKEN) == other_owner_before


def test_explicit_new_run_resupply_is_not_old_run_replay(tmp_path):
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
        assert supplied["episodic"]["run_id"] == NEW_RUN
        assert supplied["episodic"]["memory_id"] != episodic_id
        assert _by_key(supplied, TARGET_KEY)["memory_id"] != target_id
        assert _by_key(supplied, TARGET_KEY)["content"] == TARGET_CONTENT
        assert _by_key(supplied, CONTROL_KEY)["memory_id"] == control_id
        assert _by_key(supplied, CONTROL_KEY)["content"] == CONTROL_CONTENT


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
    semantic = store.list_semantic(owner, include_inactive=True, now=T1)
    return {
        "episodic": [(item.memory_id, item.content, item.source) for item in episodic],
        "semantic": [
            (item.memory_id, item.fact_key, item.content, item.source, item.active)
            for item in semantic
        ],
    }


def _fact(store: SQLiteMemoryStore, owner: str, key: str):
    return next(
        item for item in store.list_semantic(owner, include_inactive=True, now=T1)
        if item.fact_key == key
    )


def test_resume_replay_after_deleting_fact_only_keeps_summary_without_rebuild(tmp_path):
    pytest.importorskip("langgraph.graph")
    thread, run = uuid4(), uuid4()
    row_a = _resume_row(thread, run, QUESTION_A)
    row_b = _resume_row(thread, run, QUESTION_B)
    db_path = tmp_path / "resume-delete-fact.sqlite3"

    store, memory_service = _open_memory(db_path)
    try:
        _session_service(memory_service, row_a).resume(OWNER_A, "analyst", thread, run)
        _session_service(memory_service, row_b).resume(OWNER_B, "analyst", thread, run)
        episodic_id = _owner_snapshot(store, OWNER_A)["episodic"][0][0]
        target_id = _fact(store, OWNER_A, TARGET_KEY).memory_id
        control_id = _fact(store, OWNER_A, CONTROL_KEY).memory_id
        other_owner_before = _owner_snapshot(store, OWNER_B)

        assert memory_service.delete(OWNER_A, target_id) is True
        assert target_id not in {item.memory_id for item in store.list_semantic(OWNER_A, include_inactive=True, now=T1)}
    finally:
        store.close()

    store, memory_service = _open_memory(db_path)
    try:
        service = _session_service(memory_service, row_a)
        for _ in range(2):
            service.resume(OWNER_A, "analyst", thread, run)

        snapshot = _owner_snapshot(store, OWNER_A)
        assert [row[0] for row in snapshot["episodic"]] == [episodic_id]
        assert [row[0] for row in snapshot["semantic"]] == [control_id]
        assert target_id not in {row[0] for row in snapshot["semantic"]}

        context = memory_service.context(OWNER_A, "回答风格是什么？")
        assert [item.tier for item in context.items] == ["episodic"]
        assert context.items[0].memory_id == episodic_id
        assert "简洁" in context.items[0].content

        assert _owner_snapshot(store, OWNER_B) == other_owner_before
    finally:
        store.close()


def test_resume_replay_after_deleting_summary_and_fact_rebuilds_both_layers(tmp_path):
    pytest.importorskip("langgraph.graph")
    thread, run = uuid4(), uuid4()
    row_a = _resume_row(thread, run, QUESTION_A)
    row_b = _resume_row(thread, run, QUESTION_B)
    db_path = tmp_path / "resume-delete-summary-fact.sqlite3"

    store, memory_service = _open_memory(db_path)
    try:
        _session_service(memory_service, row_a).resume(OWNER_A, "analyst", thread, run)
        _session_service(memory_service, row_b).resume(OWNER_B, "analyst", thread, run)
        episodic_id = _owner_snapshot(store, OWNER_A)["episodic"][0][0]
        target_id = _fact(store, OWNER_A, TARGET_KEY).memory_id
        control_id = _fact(store, OWNER_A, CONTROL_KEY).memory_id
        other_owner_before = _owner_snapshot(store, OWNER_B)

        assert memory_service.delete(OWNER_A, target_id) is True
        assert memory_service.delete(OWNER_A, episodic_id) is True
        assert _owner_snapshot(store, OWNER_A)["episodic"] == []
        assert [row[0] for row in _owner_snapshot(store, OWNER_A)["semantic"]] == [control_id]
    finally:
        store.close()

    store, memory_service = _open_memory(db_path)
    try:
        service = _session_service(memory_service, row_a)
        service.resume(OWNER_A, "analyst", thread, run)
        first = _owner_snapshot(store, OWNER_A)
        service.resume(OWNER_A, "analyst", thread, run)
        second = _owner_snapshot(store, OWNER_A)

        rebuilt_episodic_id = first["episodic"][0][0]
        rebuilt_target_id = _fact(store, OWNER_A, TARGET_KEY).memory_id
        assert rebuilt_episodic_id != episodic_id
        assert rebuilt_target_id != target_id
        assert second == first
        assert [row[0] for row in second["episodic"]] == [rebuilt_episodic_id]
        assert {row[0] for row in second["semantic"]} == {control_id, rebuilt_target_id}

        context = memory_service.context(OWNER_A, "回答风格是什么？")
        by_tier = {item.tier: item for item in context.items}
        assert set(by_tier) == {"semantic", "episodic"}
        assert by_tier["semantic"].memory_id == rebuilt_target_id
        assert by_tier["semantic"].content == TARGET_CONTENT
        assert by_tier["semantic"].source == (
            f"thread:{thread}/run:{run}/semantic:{rebuilt_target_id}"
        )
        assert by_tier["episodic"].memory_id == rebuilt_episodic_id
        assert by_tier["episodic"].source == (
            f"thread:{thread}/run:{run}/episodic:{rebuilt_episodic_id}"
        )

        assert _owner_snapshot(store, OWNER_B) == other_owner_before
    finally:
        store.close()
