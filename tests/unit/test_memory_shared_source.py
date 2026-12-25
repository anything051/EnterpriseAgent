"""EA-018: cross-run shared fact deletion and source-boundary checks."""

from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
import sqlite3
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from enterprise_rag.apps.enterprise_agent.api import create_enterprise_app
from enterprise_rag.apps.enterprise_agent.contracts import AgentReport, TaskInput
from enterprise_rag.apps.enterprise_agent.memory import (
    FactCandidate,
    MemoryService,
    SQLiteMemoryStore,
)
from enterprise_rag.config import Settings


ANALYST_TOKEN = "memory-shared-source-analyst-fixture-token-0001"
VIEWER_TOKEN = "memory-shared-source-viewer-fixture-token-00001"
THREAD = "thread-shared-source"
RUN_A = "run-shared-a"
RUN_B = "run-shared-b"
RUN_C = "run-shared-c"
RUN_D = "run-shared-d"
RUN_E = "run-shared-e"
T0 = datetime(2026, 6, 1, 9, tzinfo=timezone.utc)
CLOCK_NOW = datetime(2026, 6, 2, 9, tzinfo=timezone.utc)
VALID_UNTIL = datetime(2026, 7, 1, 9, tzinfo=timezone.utc)
VALID_UNTIL_ALT = datetime(2026, 8, 1, 9, tzinfo=timezone.utc)

TARGET_KEY = "preference:response_style"
TARGET_CONTENT = "以后回答风格是简洁"
CONTROL_KEY = "identity:name"
CONTROL_CONTENT = "Alice"
TARGET_QUERY = "回答风格是什么？"
CONTROL_QUERY = "Alice"

ANALYST_OWNER = sha256(
    b"enterprise-thread-v1\0" + b"analyst\0" + ANALYST_TOKEN.encode()
).hexdigest()
VIEWER_OWNER = sha256(
    b"enterprise-thread-v1\0" + b"viewer\0" + VIEWER_TOKEN.encode()
).hexdigest()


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
    import enterprise_rag.apps.enterprise_agent.memory.store as memory_store_module

    monkeypatch.setattr(memory_service_module, "datetime", _FixedClock)
    monkeypatch.setattr(memory_store_module, "datetime", _FixedClock)
    return CLOCK_NOW


def _memory_app(db_path):
    settings = Settings(
        _env_file=None,
        database_url="postgresql://unused",
        app_id="memory-shared-source-test",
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


def _facts() -> list[dict]:
    return [
        {
            "kind": "preference",
            "fact_key": TARGET_KEY,
            "content": TARGET_CONTENT,
            "confidence": 0.95,
            "valid_until": VALID_UNTIL.isoformat(),
        },
        {
            "kind": "fact",
            "fact_key": CONTROL_KEY,
            "content": CONTROL_CONTENT,
            "confidence": 0.9,
        },
    ]


def _fact(
    key: str,
    content: str,
    *,
    kind: str = "fact",
    valid_until: datetime | None = None,
) -> dict:
    payload = {"kind": kind, "fact_key": key, "content": content, "confidence": 0.9}
    if valid_until is not None:
        payload["valid_until"] = valid_until.isoformat()
    return payload


def _post_session_response(
    client: TestClient,
    token: str,
    *,
    run_id: str,
    thread_id: str = THREAD,
    label: str | None = None,
    facts: list[dict] | None = None,
):
    return client.post(
        "/agent/memories/sessions",
        headers=_headers(token),
        json={
            "thread_id": thread_id,
            "run_id": run_id,
            "occurred_at": T0.isoformat(),
            "messages": [{"role": "user", "content": f"合成会话 {label or run_id}"}],
            "facts": _facts() if facts is None else facts,
        },
    )


def _post_session(
    client: TestClient,
    token: str,
    *,
    run_id: str,
    thread_id: str = THREAD,
    facts: list[dict] | None = None,
) -> dict:
    response = _post_session_response(
        client, token, run_id=run_id, thread_id=thread_id, facts=facts,
    )
    assert response.status_code == 201, response.text
    return response.json()


def _by_key(payload: dict, key: str) -> dict:
    return next(item for item in payload["semantic"] if item["fact_key"] == key)


def _delete(client: TestClient, token: str, memory_id: str) -> None:
    response = client.delete(f"/agent/memories/{memory_id}", headers=_headers(token))
    assert response.status_code == 204, response.text


def _normalized_datetime(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return value.astimezone(timezone.utc).isoformat()


def _api_snapshot(client: TestClient, token: str) -> dict:
    response = client.get(
        "/agent/memories", headers=_headers(token), params={"include_inactive": "true"},
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["working"] == []
    return {
        "episodic": tuple(sorted(
            (
                item["memory_id"],
                item["tier"],
                item["content"],
                item["source"],
                item["source_session"],
                item["thread_id"],
                item["run_id"],
                _normalized_datetime(item["created_at"]),
                _normalized_datetime(item["occurred_at"]),
                item["active"],
            )
            for item in payload["episodic"]
        )),
        "semantic": tuple(sorted(
            (
                (
                    item["memory_id"],
                    item["tier"],
                    item["fact_key"],
                    item["content"],
                    item["source"],
                    item["source_session"],
                    item["thread_id"],
                    item["run_id"],
                    _normalized_datetime(item["created_at"]),
                    _normalized_datetime(item["occurred_at"]),
                    _normalized_datetime(item["valid_until"]),
                    item["active"],
                )
                for item in payload["semantic"]
            ),
            key=lambda row: (row[2], row[0]),
        )),
    }


def _store_snapshot(store: SQLiteMemoryStore, owner: str) -> dict:
    episodic = store.list_episodic(owner)
    semantic = store.list_semantic(owner, include_inactive=True, now=CLOCK_NOW)
    return {
        "episodic": tuple(sorted(
            (
                item.memory_id,
                item.tier,
                item.content,
                item.source,
                item.source_session,
                item.thread_id,
                item.run_id,
                _normalized_datetime(item.created_at),
                _normalized_datetime(item.occurred_at),
                item.active,
            )
            for item in episodic
        )),
        "semantic": tuple(sorted(
            (
                (
                    item.memory_id,
                    item.tier,
                    item.fact_key,
                    item.content,
                    item.source,
                    item.source_session,
                    item.thread_id,
                    item.run_id,
                    _normalized_datetime(item.created_at),
                    _normalized_datetime(item.occurred_at),
                    _normalized_datetime(item.valid_until),
                    item.active,
                )
                for item in semantic
            ),
            key=lambda row: (row[2], row[0]),
        )),
    }


def _semantic_by_key(snapshot: dict) -> dict[str, tuple]:
    return {row[2]: row for row in snapshot["semantic"]}


def _episodic_by_run(snapshot: dict) -> dict[str, tuple]:
    return {row[6]: row for row in snapshot["episodic"]}


def _context(client: TestClient, token: str, query: str) -> list[dict]:
    response = client.get(
        "/agent/memories/context", headers=_headers(token), params={"query": query},
    )
    assert response.status_code == 200, response.text
    return response.json()["items"]


def _semantic_context(client: TestClient, token: str, query: str, key: str) -> list[dict]:
    return [
        item for item in _context(client, token, query)
        if item["tier"] == "semantic" and item["fact_key"] == key
    ]


def _assert_target_context(client: TestClient, token: str, expected_id: str, expected_source: str) -> None:
    items = _semantic_context(client, token, TARGET_QUERY, TARGET_KEY)
    assert [
        (item["memory_id"], item["source"], item["content"], item["active"])
        for item in items
    ] == [(expected_id, expected_source, TARGET_CONTENT, True)]


def _assert_control_context(client: TestClient, token: str, expected_id: str, expected_source: str) -> None:
    items = _semantic_context(client, token, CONTROL_QUERY, CONTROL_KEY)
    assert [
        (item["memory_id"], item["source"], item["content"], item["active"])
        for item in items
    ] == [(expected_id, expected_source, CONTROL_CONTENT, True)]


def _assert_no_target_context(client: TestClient, token: str) -> None:
    assert _semantic_context(client, token, TARGET_QUERY, TARGET_KEY) == []
    assert all(TARGET_CONTENT not in item["content"] for item in _context(client, token, TARGET_QUERY))


def _assert_summary_context(
    client: TestClient,
    token: str,
    *,
    run_id: str,
    expected_id: str,
    thread_id: str = THREAD,
) -> None:
    items = _context(client, token, f"合成会话 {run_id}")
    matches = [
        item for item in items
        if item["tier"] == "episodic" and item["run_id"] == run_id
    ]
    assert [
        (item["memory_id"], item["source"], item["content"], item["active"])
        for item in matches
    ] == [(
        expected_id,
        f"thread:{thread_id}/run:{run_id}/episodic:{expected_id}",
        f"1条消息；用户：合成会话 {run_id}",
        True,
    )]


def _markers(db_path) -> list[dict]:
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        return [
            dict(row)
            for row in conn.execute(
                "SELECT source_digest, deleted_at FROM deleted_memory_sources ORDER BY source_digest"
            ).fetchall()
        ]


def _source_digest(owner: str, thread: str, run: str) -> str:
    digest = sha256(b"enterprise-memory-source-v1\0")
    for part in (owner, thread, run):
        encoded = part.encode("utf-8")
        digest.update(len(encoded).to_bytes(8, "big"))
        digest.update(encoded)
    return digest.hexdigest()


def _reuse_digests(db_path, memory_id: str) -> list[str]:
    with sqlite3.connect(db_path) as conn:
        return [
            row[0]
            for row in conn.execute(
                "SELECT source_digest FROM semantic_memory_reusers "
                "WHERE memory_id=? ORDER BY source_digest",
                (memory_id,),
            ).fetchall()
        ]


def _seed_shared(
    client: TestClient,
    *,
    thread_id: str = THREAD,
    run_a: str = RUN_A,
    run_b: str = RUN_B,
    viewer: bool = False,
) -> dict:
    created_a = _post_session(client, ANALYST_TOKEN, run_id=run_a, thread_id=thread_id)
    created_b = _post_session(client, ANALYST_TOKEN, run_id=run_b, thread_id=thread_id)
    created_viewer = (
        _post_session(client, VIEWER_TOKEN, run_id=run_a, thread_id=thread_id)
        if viewer else None
    )
    target_a = _by_key(created_a, TARGET_KEY)
    target_b = _by_key(created_b, TARGET_KEY)
    control_a = _by_key(created_a, CONTROL_KEY)
    control_b = _by_key(created_b, CONTROL_KEY)
    assert target_b["memory_id"] == target_a["memory_id"]
    assert target_b["source"] == target_a["source"]
    assert target_b["run_id"] == run_a
    assert target_b["active"] is True
    assert control_b["memory_id"] == control_a["memory_id"]
    assert control_b["source"] == control_a["source"]
    assert control_b["run_id"] == run_a
    assert control_b["active"] is True
    return {
        "a": created_a,
        "b": created_b,
        "viewer": created_viewer,
        "target_id": target_a["memory_id"],
        "target_source": target_a["source"],
        "control_id": control_a["memory_id"],
        "control_source": control_a["source"],
        "episodic_a": created_a["episodic"]["memory_id"],
        "episodic_b": created_b["episodic"]["memory_id"],
        "viewer_target_id": _by_key(created_viewer, TARGET_KEY)["memory_id"] if created_viewer else None,
        "viewer_control_id": _by_key(created_viewer, CONTROL_KEY)["memory_id"] if created_viewer else None,
    }


def _seed_shared_and_delete(client: TestClient, **kwargs) -> dict:
    seeded = _seed_shared(client, **kwargs)
    viewer_before = _api_snapshot(client, VIEWER_TOKEN) if seeded["viewer"] is not None else None
    _delete(client, ANALYST_TOKEN, seeded["target_id"])
    after_delete = _api_snapshot(client, ANALYST_TOKEN)
    return {**seeded, "viewer_before": viewer_before, "after_delete": after_delete}


def test_shared_fact_owner_source_delete_marker_reopen_and_owner_isolation(tmp_path, fixed_memory_clock):
    db_path = tmp_path / "shared-source.sqlite3"
    with TestClient(_memory_app(db_path)) as client:
        seeded = _seed_shared(client, viewer=True)
        target_a = _by_key(seeded["a"], TARGET_KEY)
        control_a = _by_key(seeded["a"], CONTROL_KEY)
        target_b = _by_key(seeded["b"], TARGET_KEY)
        viewer_target = _by_key(seeded["viewer"], TARGET_KEY)

        assert seeded["episodic_a"] != seeded["episodic_b"]
        assert target_a["memory_id"] == target_b["memory_id"] == seeded["target_id"]
        assert target_a["source"] == target_b["source"] == seeded["target_source"]
        assert target_a["source_session"] == f"{THREAD}/{RUN_A}"
        assert target_b["source_session"] == f"{THREAD}/{RUN_A}"
        assert target_a["run_id"] == target_b["run_id"] == RUN_A
        assert target_a["content"] == target_b["content"] == TARGET_CONTENT
        assert target_a["active"] is True and target_b["active"] is True
        assert _normalized_datetime(target_a["valid_until"]) == VALID_UNTIL.isoformat()
        assert control_a["memory_id"] == _by_key(seeded["b"], CONTROL_KEY)["memory_id"]
        assert control_a["source"] == f"thread:{THREAD}/run:{RUN_A}/semantic:{seeded['control_id']}"
        assert viewer_target["memory_id"] != seeded["target_id"]
        assert viewer_target["content"] == TARGET_CONTENT
        assert viewer_target["active"] is True

        before = _api_snapshot(client, ANALYST_TOKEN)
        viewer_before = _api_snapshot(client, VIEWER_TOKEN)
        assert set(_episodic_by_run(before)) == {RUN_A, RUN_B}
        assert set(_semantic_by_key(before)) == {TARGET_KEY, CONTROL_KEY}
        assert len(before["semantic"]) == 2
        assert len(viewer_before["semantic"]) == 2
        _assert_target_context(client, ANALYST_TOKEN, seeded["target_id"], seeded["target_source"])
        _assert_control_context(client, ANALYST_TOKEN, seeded["control_id"], seeded["control_source"])
        _assert_target_context(
            client,
            VIEWER_TOKEN,
            seeded["viewer_target_id"],
            f"thread:{THREAD}/run:{RUN_A}/semantic:{seeded['viewer_target_id']}",
        )

        _delete(client, ANALYST_TOKEN, seeded["target_id"])
        after_delete = _api_snapshot(client, ANALYST_TOKEN)
        after_delete_viewer = _api_snapshot(client, VIEWER_TOKEN)
        assert after_delete == {
            "episodic": before["episodic"],
            "semantic": tuple(row for row in before["semantic"] if row[2] == CONTROL_KEY),
        }
        assert after_delete_viewer == viewer_before
        assert seeded["target_id"] not in {row[0] for row in after_delete["semantic"]}
        _assert_no_target_context(client, ANALYST_TOKEN)
        _assert_control_context(client, ANALYST_TOKEN, seeded["control_id"], seeded["control_source"])
        _assert_summary_context(
            client, ANALYST_TOKEN, run_id=RUN_A, expected_id=seeded["episodic_a"],
        )
        _assert_summary_context(
            client, ANALYST_TOKEN, run_id=RUN_B, expected_id=seeded["episodic_b"],
        )
        _assert_target_context(
            client,
            VIEWER_TOKEN,
            seeded["viewer_target_id"],
            f"thread:{THREAD}/run:{RUN_A}/semantic:{seeded['viewer_target_id']}",
        )

    with TestClient(_memory_app(db_path)) as reopened_client:
        assert _api_snapshot(reopened_client, ANALYST_TOKEN) == after_delete
        assert _api_snapshot(reopened_client, VIEWER_TOKEN) == viewer_before
        _assert_no_target_context(reopened_client, ANALYST_TOKEN)
        _assert_control_context(
            reopened_client, ANALYST_TOKEN, seeded["control_id"], seeded["control_source"],
        )
        _assert_summary_context(
            reopened_client, ANALYST_TOKEN, run_id=RUN_A, expected_id=seeded["episodic_a"],
        )
        _assert_summary_context(
            reopened_client, ANALYST_TOKEN, run_id=RUN_B, expected_id=seeded["episodic_b"],
        )
        _assert_target_context(
            reopened_client,
            VIEWER_TOKEN,
            seeded["viewer_target_id"],
            f"thread:{THREAD}/run:{RUN_A}/semantic:{seeded['viewer_target_id']}",
        )

    store = SQLiteMemoryStore(db_path)
    try:
        assert store.is_source_deleted(ANALYST_OWNER, THREAD, RUN_A) is True
        assert store.is_source_deleted(ANALYST_OWNER, THREAD, RUN_B) is True
        assert store.is_source_deleted(VIEWER_OWNER, THREAD, RUN_A) is False
        assert _store_snapshot(store, ANALYST_OWNER) == after_delete
        assert _store_snapshot(store, VIEWER_OWNER) == viewer_before
    finally:
        store.close()

    markers = _markers(db_path)
    assert len(markers) == 2
    assert {marker["source_digest"] for marker in markers} == {
        _source_digest(ANALYST_OWNER, THREAD, RUN_A),
        _source_digest(ANALYST_OWNER, THREAD, RUN_B),
    }
    assert all(marker["deleted_at"] == CLOCK_NOW.isoformat() for marker in markers)
    assert _reuse_digests(db_path, seeded["target_id"]) == []
    assert _reuse_digests(db_path, seeded["control_id"]) == [
        _source_digest(ANALYST_OWNER, THREAD, RUN_B),
    ]


def test_old_run_a_replay_after_shared_delete_is_blocked_twice(tmp_path, fixed_memory_clock):
    db_path = tmp_path / "replay-run-a.sqlite3"
    with TestClient(_memory_app(db_path)) as client:
        seeded = _seed_shared_and_delete(client, viewer=True)
        before = _api_snapshot(client, ANALYST_TOKEN)
        viewer_before = _api_snapshot(client, VIEWER_TOKEN)
        assert before == seeded["after_delete"]

        for _ in range(2):
            response = _post_session_response(client, ANALYST_TOKEN, run_id=RUN_A)
            assert response.status_code == 409, response.text
            payload = response.json()
            assert payload["error"]["code"] == "memory_source_deleted"
            assert seeded["target_id"] not in response.text
            assert TARGET_CONTENT not in response.text
            assert _api_snapshot(client, ANALYST_TOKEN) == before
            assert _api_snapshot(client, VIEWER_TOKEN) == viewer_before
            _assert_no_target_context(client, ANALYST_TOKEN)
            _assert_control_context(client, ANALYST_TOKEN, seeded["control_id"], seeded["control_source"])
            _assert_summary_context(
                client, ANALYST_TOKEN, run_id=RUN_B, expected_id=seeded["episodic_b"],
            )

    store = SQLiteMemoryStore(db_path)
    try:
        assert store.is_source_deleted(ANALYST_OWNER, THREAD, RUN_A) is True
        assert store.is_source_deleted(ANALYST_OWNER, THREAD, RUN_B) is True
        assert store.is_source_deleted(VIEWER_OWNER, THREAD, RUN_A) is False
    finally:
        store.close()
    markers = _markers(db_path)
    assert len(markers) == 2
    assert {marker["source_digest"] for marker in markers} == {
        _source_digest(ANALYST_OWNER, THREAD, RUN_A),
        _source_digest(ANALYST_OWNER, THREAD, RUN_B),
    }


def test_old_run_b_replay_after_shared_delete_is_blocked_twice(tmp_path, fixed_memory_clock):
    db_path = tmp_path / "replay-run-b.sqlite3"
    with TestClient(_memory_app(db_path)) as client:
        seeded = _seed_shared_and_delete(client, viewer=True)
        before = _api_snapshot(client, ANALYST_TOKEN)
        viewer_before = _api_snapshot(client, VIEWER_TOKEN)
        assert before == seeded["after_delete"]
        assert len(before["semantic"]) == 1

        for _ in range(2):
            response = _post_session_response(client, ANALYST_TOKEN, run_id=RUN_B)
            assert response.status_code == 409, response.text
            payload = response.json()
            assert payload["error"]["code"] == "memory_source_deleted"
            assert seeded["target_id"] not in response.text
            assert TARGET_CONTENT not in response.text
            assert _api_snapshot(client, ANALYST_TOKEN) == before
            assert _api_snapshot(client, VIEWER_TOKEN) == viewer_before
            _assert_no_target_context(client, ANALYST_TOKEN)
            _assert_control_context(client, ANALYST_TOKEN, seeded["control_id"], seeded["control_source"])
            _assert_summary_context(
                client, ANALYST_TOKEN, run_id=RUN_B, expected_id=seeded["episodic_b"],
            )

    with TestClient(_memory_app(db_path)) as reopened_client:
        response = _post_session_response(reopened_client, ANALYST_TOKEN, run_id=RUN_B)
        assert response.status_code == 409, response.text
        assert response.json()["error"]["code"] == "memory_source_deleted"
        assert _api_snapshot(reopened_client, ANALYST_TOKEN) == before
        assert _api_snapshot(reopened_client, VIEWER_TOKEN) == viewer_before

    store = SQLiteMemoryStore(db_path)
    try:
        assert store.is_source_deleted(ANALYST_OWNER, THREAD, RUN_A) is True
        assert store.is_source_deleted(ANALYST_OWNER, THREAD, RUN_B) is True
        assert store.is_source_deleted(ANALYST_OWNER, THREAD, RUN_C) is False
        assert store.is_source_deleted(VIEWER_OWNER, THREAD, RUN_A) is False
    finally:
        store.close()
    markers = _markers(db_path)
    assert len(markers) == 2
    assert {marker["source_digest"] for marker in markers} == {
        _source_digest(ANALYST_OWNER, THREAD, RUN_A),
        _source_digest(ANALYST_OWNER, THREAD, RUN_B),
    }
    assert _reuse_digests(db_path, seeded["target_id"]) == []


def test_new_run_c_after_shared_delete_resupplies_fact_under_c(tmp_path, fixed_memory_clock):
    db_path = tmp_path / "resupply-run-c.sqlite3"
    with TestClient(_memory_app(db_path)) as client:
        seeded = _seed_shared_and_delete(client, viewer=True)
        before = _api_snapshot(client, ANALYST_TOKEN)
        viewer_before = _api_snapshot(client, VIEWER_TOKEN)
        assert before == seeded["after_delete"]

        created_c = _post_session(client, ANALYST_TOKEN, run_id=RUN_C)
        target_c = _by_key(created_c, TARGET_KEY)
        control_c = _by_key(created_c, CONTROL_KEY)
        assert created_c["episodic"]["memory_id"] not in {seeded["episodic_a"], seeded["episodic_b"]}
        assert created_c["episodic"]["run_id"] == RUN_C
        assert target_c["memory_id"] != seeded["target_id"]
        assert target_c["source"] == f"thread:{THREAD}/run:{RUN_C}/semantic:{target_c['memory_id']}"
        assert target_c["source_session"] == f"{THREAD}/{RUN_C}"
        assert target_c["run_id"] == RUN_C
        assert target_c["content"] == TARGET_CONTENT
        assert target_c["active"] is True
        assert control_c["memory_id"] == seeded["control_id"]
        assert control_c["source"] == seeded["control_source"]

        after_c = _api_snapshot(client, ANALYST_TOKEN)
        semantic = _semantic_by_key(after_c)
        episodic = _episodic_by_run(after_c)
        assert set(episodic) == {RUN_A, RUN_B, RUN_C}
        assert set(semantic) == {TARGET_KEY, CONTROL_KEY}
        assert semantic[TARGET_KEY][0] == target_c["memory_id"]
        assert semantic[TARGET_KEY][4] == target_c["source"]
        assert semantic[TARGET_KEY][7] == RUN_C
        assert semantic[TARGET_KEY][11] is True
        assert semantic[CONTROL_KEY][0] == seeded["control_id"]
        assert semantic[CONTROL_KEY][4] == seeded["control_source"]
        assert _api_snapshot(client, VIEWER_TOKEN) == viewer_before
        _assert_target_context(client, ANALYST_TOKEN, target_c["memory_id"], target_c["source"])
        _assert_control_context(client, ANALYST_TOKEN, seeded["control_id"], seeded["control_source"])
        _assert_summary_context(
            client, ANALYST_TOKEN, run_id=RUN_C, expected_id=created_c["episodic"]["memory_id"],
        )

    store = SQLiteMemoryStore(db_path)
    try:
        assert store.is_source_deleted(ANALYST_OWNER, THREAD, RUN_A) is True
        assert store.is_source_deleted(ANALYST_OWNER, THREAD, RUN_B) is True
        assert store.is_source_deleted(ANALYST_OWNER, THREAD, RUN_C) is False
        assert store.is_source_deleted(VIEWER_OWNER, THREAD, RUN_A) is False
    finally:
        store.close()
    markers = _markers(db_path)
    assert len(markers) == 2
    assert {marker["source_digest"] for marker in markers} == {
        _source_digest(ANALYST_OWNER, THREAD, RUN_A),
        _source_digest(ANALYST_OWNER, THREAD, RUN_B),
    }
    assert _reuse_digests(db_path, target_c["memory_id"]) == []


def test_reuse_association_deduplicated_and_delete_marks_each_reuser(tmp_path, fixed_memory_clock):
    db_path = tmp_path / "reuse-dedupe.sqlite3"
    with TestClient(_memory_app(db_path)) as client:
        created_a = _post_session(client, ANALYST_TOKEN, run_id=RUN_A)
        target_id = _by_key(created_a, TARGET_KEY)["memory_id"]
        assert _reuse_digests(db_path, target_id) == []
        _post_session(client, ANALYST_TOKEN, run_id=RUN_A)
        assert _reuse_digests(db_path, target_id) == []
        created_b = _post_session(client, ANALYST_TOKEN, run_id=RUN_B)
        assert _by_key(created_b, TARGET_KEY)["memory_id"] == target_id
        _post_session(client, ANALYST_TOKEN, run_id=RUN_B)
        assert _reuse_digests(db_path, target_id) == [
            _source_digest(ANALYST_OWNER, THREAD, RUN_B),
        ]
        created_d = _post_session(client, ANALYST_TOKEN, run_id=RUN_D)
        assert _by_key(created_d, TARGET_KEY)["memory_id"] == target_id
        assert _reuse_digests(db_path, target_id) == sorted([
            _source_digest(ANALYST_OWNER, THREAD, RUN_B),
            _source_digest(ANALYST_OWNER, THREAD, RUN_D),
        ])
        created_viewer = _post_session(client, VIEWER_TOKEN, run_id=RUN_A)
        viewer_before = _api_snapshot(client, VIEWER_TOKEN)
        assert _by_key(created_viewer, TARGET_KEY)["memory_id"] != target_id
        assert _reuse_digests(db_path, target_id) == sorted([
            _source_digest(ANALYST_OWNER, THREAD, RUN_B),
            _source_digest(ANALYST_OWNER, THREAD, RUN_D),
        ])

        _delete(client, ANALYST_TOKEN, target_id)
        after_delete = _api_snapshot(client, ANALYST_TOKEN)
        assert _reuse_digests(db_path, target_id) == []
        assert _api_snapshot(client, VIEWER_TOKEN) == viewer_before
        for run_id in (RUN_B, RUN_D):
            response = _post_session_response(client, ANALYST_TOKEN, run_id=run_id)
            assert response.status_code == 409, response.text
            assert response.json()["error"]["code"] == "memory_source_deleted"
            assert _api_snapshot(client, ANALYST_TOKEN) == after_delete
            assert _api_snapshot(client, VIEWER_TOKEN) == viewer_before

        created_c = _post_session(client, ANALYST_TOKEN, run_id=RUN_C)
        assert _by_key(created_c, TARGET_KEY)["memory_id"] != target_id
        assert _by_key(created_c, TARGET_KEY)["run_id"] == RUN_C
        assert _api_snapshot(client, VIEWER_TOKEN) == viewer_before

    markers = _markers(db_path)
    assert len(markers) == 3
    assert {marker["source_digest"] for marker in markers} == {
        _source_digest(ANALYST_OWNER, THREAD, RUN_A),
        _source_digest(ANALYST_OWNER, THREAD, RUN_B),
        _source_digest(ANALYST_OWNER, THREAD, RUN_D),
    }
    assert _source_digest(ANALYST_OWNER, THREAD, RUN_C) not in {
        marker["source_digest"] for marker in markers
    }
    assert _source_digest(VIEWER_OWNER, THREAD, RUN_A) not in {
        marker["source_digest"] for marker in markers
    }


def test_deleting_summary_only_does_not_propagate_marker_to_reusers(tmp_path, fixed_memory_clock):
    db_path = tmp_path / "summary-only.sqlite3"
    with TestClient(_memory_app(db_path)) as client:
        seeded = _seed_shared(client, viewer=True)
        target_a = _by_key(seeded["a"], TARGET_KEY)
        viewer_before = _api_snapshot(client, VIEWER_TOKEN)
        _delete(client, ANALYST_TOKEN, seeded["episodic_a"])

        markers = _markers(db_path)
        assert markers == [{
            "source_digest": _source_digest(ANALYST_OWNER, THREAD, RUN_A),
            "deleted_at": CLOCK_NOW.isoformat(),
        }]
        assert _reuse_digests(db_path, seeded["target_id"]) == [
            _source_digest(ANALYST_OWNER, THREAD, RUN_B),
        ]
        _assert_target_context(client, ANALYST_TOKEN, seeded["target_id"], target_a["source"])
        replay_b = _post_session(client, ANALYST_TOKEN, run_id=RUN_B)
        assert _by_key(replay_b, TARGET_KEY)["memory_id"] == seeded["target_id"]
        assert _by_key(replay_b, TARGET_KEY)["source"] == target_a["source"]
        assert _reuse_digests(db_path, seeded["target_id"]) == [
            _source_digest(ANALYST_OWNER, THREAD, RUN_B),
        ]
        assert _api_snapshot(client, VIEWER_TOKEN) == viewer_before

    store = SQLiteMemoryStore(db_path)
    try:
        assert store.is_source_deleted(ANALYST_OWNER, THREAD, RUN_A) is True
        assert store.is_source_deleted(ANALYST_OWNER, THREAD, RUN_B) is False
        assert store.is_source_deleted(VIEWER_OWNER, THREAD, RUN_A) is False
    finally:
        store.close()


def test_reuse_association_write_failure_rolls_back_session(tmp_path, fixed_memory_clock):
    db_path = tmp_path / "reuse-failure.sqlite3"
    with TestClient(_memory_app(db_path)) as client:
        created_a = _post_session(client, ANALYST_TOKEN, run_id=RUN_A)
        target_id = _by_key(created_a, TARGET_KEY)["memory_id"]
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "CREATE TRIGGER fail_reuse BEFORE INSERT ON semantic_memory_reusers "
            "BEGIN SELECT RAISE(ABORT, 'reuse write failed'); END"
        )
    fact = FactCandidate(
        kind="preference",
        fact_key=TARGET_KEY,
        content=TARGET_CONTENT,
        confidence=0.95,
        valid_until=VALID_UNTIL,
    )
    store = SQLiteMemoryStore(db_path)
    try:
        before = _store_snapshot(store, ANALYST_OWNER)
        with pytest.raises(sqlite3.IntegrityError):
            store.record_session(
                ANALYST_OWNER, THREAD, RUN_B, "合成会话 B", T0, CLOCK_NOW, 1, [fact],
            )
        assert _store_snapshot(store, ANALYST_OWNER) == before
        assert store.has_episodic(ANALYST_OWNER, THREAD, RUN_B) is False
        assert _reuse_digests(db_path, target_id) == []

        store._conn.execute("DROP TRIGGER fail_reuse")
        store._conn.commit()
        store.record_session(
            ANALYST_OWNER, THREAD, RUN_B, "合成会话 B", T0, CLOCK_NOW, 1, [fact],
        )
        assert store.has_episodic(ANALYST_OWNER, THREAD, RUN_B) is True
        assert _reuse_digests(db_path, target_id) == [
            _source_digest(ANALYST_OWNER, THREAD, RUN_B),
        ]
    finally:
        store.close()


def test_delete_marker_failure_rolls_back_delete_and_associations(tmp_path, fixed_memory_clock):
    db_path = tmp_path / "delete-failure.sqlite3"
    with TestClient(_memory_app(db_path)) as client:
        seeded = _seed_shared(client)
        target_id = seeded["target_id"]
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "CREATE TRIGGER fail_second_marker BEFORE INSERT ON deleted_memory_sources "
            "WHEN (SELECT COUNT(*) FROM deleted_memory_sources) >= 1 "
            "BEGIN SELECT RAISE(ABORT, 'marker write failed'); END"
        )
    store = SQLiteMemoryStore(db_path)
    try:
        before = _store_snapshot(store, ANALYST_OWNER)
        expected_reusers = [_source_digest(ANALYST_OWNER, THREAD, RUN_B)]
        assert _reuse_digests(db_path, target_id) == expected_reusers
        with pytest.raises(sqlite3.IntegrityError):
            store.delete(ANALYST_OWNER, target_id)
        assert store.get(ANALYST_OWNER, target_id) is not None
        assert _store_snapshot(store, ANALYST_OWNER) == before
        assert _reuse_digests(db_path, target_id) == expected_reusers
        assert _markers(db_path) == []
        assert store.is_source_deleted(ANALYST_OWNER, THREAD, RUN_A) is False
        assert store.is_source_deleted(ANALYST_OWNER, THREAD, RUN_B) is False
    finally:
        store.close()

    with sqlite3.connect(db_path) as conn:
        conn.execute("DROP TRIGGER fail_second_marker")
    store = SQLiteMemoryStore(db_path)
    try:
        assert store.delete(ANALYST_OWNER, target_id) is True
        assert store.get(ANALYST_OWNER, target_id) is None
        assert _reuse_digests(db_path, target_id) == []
        assert store.is_source_deleted(ANALYST_OWNER, THREAD, RUN_A) is True
        assert store.is_source_deleted(ANALYST_OWNER, THREAD, RUN_B) is True
    finally:
        store.close()
    markers = _markers(db_path)
    assert len(markers) == 2
    assert {marker["source_digest"] for marker in markers} == {
        _source_digest(ANALYST_OWNER, THREAD, RUN_A),
        _source_digest(ANALYST_OWNER, THREAD, RUN_B),
    }


def test_run_without_reuse_and_different_validity_remain_writable(tmp_path, fixed_memory_clock):
    db_path = tmp_path / "legit-paths.sqlite3"
    with TestClient(_memory_app(db_path)) as client:
        created_a = _post_session(client, ANALYST_TOKEN, run_id=RUN_A)
        target_a = _by_key(created_a, TARGET_KEY)
        control_a = _by_key(created_a, CONTROL_KEY)
        _post_session(client, ANALYST_TOKEN, run_id=RUN_B)
        created_d = _post_session(
            client, ANALYST_TOKEN, run_id=RUN_D,
            facts=[_fact(CONTROL_KEY, CONTROL_CONTENT)],
        )
        assert _by_key(created_d, CONTROL_KEY)["memory_id"] == control_a["memory_id"]
        created_e = _post_session(
            client, ANALYST_TOKEN, run_id=RUN_E,
            facts=[
                _fact(TARGET_KEY, TARGET_CONTENT, kind="preference", valid_until=VALID_UNTIL_ALT),
                _fact(CONTROL_KEY, CONTROL_CONTENT),
            ],
        )
        target_e = _by_key(created_e, TARGET_KEY)
        assert target_e["memory_id"] != target_a["memory_id"]
        assert target_e["run_id"] == RUN_E
        assert target_e["active"] is True
        assert _normalized_datetime(target_e["valid_until"]) == VALID_UNTIL_ALT.isoformat()
        created_viewer = _post_session(client, VIEWER_TOKEN, run_id=RUN_A)
        viewer_before = _api_snapshot(client, VIEWER_TOKEN)
        assert _by_key(created_viewer, TARGET_KEY)["memory_id"] != target_a["memory_id"]
        assert _reuse_digests(db_path, target_a["memory_id"]) == [
            _source_digest(ANALYST_OWNER, THREAD, RUN_B),
        ]

        _delete(client, ANALYST_TOKEN, target_a["memory_id"])
        assert _api_snapshot(client, VIEWER_TOKEN) == viewer_before
        _assert_target_context(client, ANALYST_TOKEN, target_e["memory_id"], target_e["source"])
        replay_e = _post_session(
            client, ANALYST_TOKEN, run_id=RUN_E,
            facts=[
                _fact(TARGET_KEY, TARGET_CONTENT, kind="preference", valid_until=VALID_UNTIL_ALT),
                _fact(CONTROL_KEY, CONTROL_CONTENT),
            ],
        )
        assert _by_key(replay_e, TARGET_KEY)["memory_id"] == target_e["memory_id"]
        assert _by_key(replay_e, TARGET_KEY)["source"] == target_e["source"]

        created_d_target = _post_session(client, ANALYST_TOKEN, run_id=RUN_D)
        target_d = _by_key(created_d_target, TARGET_KEY)
        assert target_d["memory_id"] not in {target_a["memory_id"], target_e["memory_id"]}
        assert target_d["run_id"] == RUN_D
        assert target_d["active"] is True
        assert _normalized_datetime(target_d["valid_until"]) == VALID_UNTIL.isoformat()
        _assert_target_context(client, ANALYST_TOKEN, target_d["memory_id"], target_d["source"])

    store = SQLiteMemoryStore(db_path)
    try:
        assert store.is_source_deleted(ANALYST_OWNER, THREAD, RUN_A) is True
        assert store.is_source_deleted(ANALYST_OWNER, THREAD, RUN_B) is True
        assert store.is_source_deleted(ANALYST_OWNER, THREAD, RUN_D) is False
        assert store.is_source_deleted(ANALYST_OWNER, THREAD, RUN_E) is False
        assert store.is_source_deleted(VIEWER_OWNER, THREAD, RUN_A) is False
        target_e_item = store.get(ANALYST_OWNER, target_e["memory_id"])
        assert target_e_item is not None
        assert target_e_item.active is False
        assert target_e_item.superseded_by == target_d["memory_id"]
    finally:
        store.close()
    markers = _markers(db_path)
    assert len(markers) == 2
    assert {marker["source_digest"] for marker in markers} == {
        _source_digest(ANALYST_OWNER, THREAD, RUN_A),
        _source_digest(ANALYST_OWNER, THREAD, RUN_B),
    }


def test_old_database_without_reuser_table_opens_without_backfill(tmp_path, fixed_memory_clock):
    db_path = tmp_path / "old-schema.sqlite3"
    with TestClient(_memory_app(db_path)) as client:
        seeded = _seed_shared(client)
        before = _api_snapshot(client, ANALYST_TOKEN)
    with sqlite3.connect(db_path) as conn:
        conn.execute("DROP TABLE semantic_memory_reusers")
    store = SQLiteMemoryStore(db_path)
    try:
        assert _store_snapshot(store, ANALYST_OWNER) == before
        assert _reuse_digests(db_path, seeded["target_id"]) == []
        assert store.delete(ANALYST_OWNER, seeded["target_id"]) is True
        assert store.is_source_deleted(ANALYST_OWNER, THREAD, RUN_A) is True
        assert store.is_source_deleted(ANALYST_OWNER, THREAD, RUN_B) is False
    finally:
        store.close()
    markers = _markers(db_path)
    assert len(markers) == 1
    assert markers[0]["source_digest"] == _source_digest(ANALYST_OWNER, THREAD, RUN_A)
    with TestClient(_memory_app(db_path)) as client:
        replay_b = _post_session(client, ANALYST_TOKEN, run_id=RUN_B)
        target_b = _by_key(replay_b, TARGET_KEY)
        assert target_b["memory_id"] != seeded["target_id"]
        assert target_b["run_id"] == RUN_B


class _FakeSessionStore:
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
    report = AgentReport(
        task_id=run,
        status="completed",
        stop_reason="done",
        sections=[],
        evidence=[],
        missing_tools=[],
        audit=[],
        model_calls=0,
        dropped_calls=0,
        elapsed_ms=0.0,
        input_tokens=None,
        output_tokens=None,
    )
    task = TaskInput(kind="sales", question=question)
    return {
        "run_id": run,
        "task": task.model_dump(mode="json"),
        "started_at": T0,
        "report": report.model_dump(mode="json"),
        "state_version": 1,
        "retry_enabled": True,
    }


def test_completed_report_resume_b_after_shared_delete_hits_retained_summary(
    tmp_path, fixed_memory_clock, monkeypatch,
):
    pytest.importorskip("langgraph.graph")
    from enterprise_rag.apps.enterprise_agent.agents.sessions import SessionService

    thread, run_a, run_b = uuid4(), uuid4(), uuid4()
    thread_id, run_a_id, run_b_id = str(thread), str(run_a), str(run_b)
    db_path = tmp_path / "resume-run-b.sqlite3"
    with TestClient(_memory_app(db_path)) as client:
        seeded = _seed_shared_and_delete(
            client, thread_id=thread_id, run_a=run_a_id, run_b=run_b_id, viewer=False,
        )
        assert seeded["after_delete"] == _api_snapshot(client, ANALYST_TOKEN)

    store = SQLiteMemoryStore(db_path)
    try:
        service = MemoryService(store)
        calls = {"has_episodic": 0, "record_session": 0}
        original_has_episodic = store.has_episodic

        def _spy_has_episodic(*args, **kwargs):
            calls["has_episodic"] += 1
            return original_has_episodic(*args, **kwargs)

        def _spy_record_session(*args, **kwargs):
            calls["record_session"] += 1
            raise AssertionError("completed resume must not record memory again")

        monkeypatch.setattr(store, "has_episodic", _spy_has_episodic)
        monkeypatch.setattr(service, "record_session", _spy_record_session)
        before = _store_snapshot(store, ANALYST_OWNER)
        assert before == seeded["after_delete"]
        assert store.is_source_deleted(ANALYST_OWNER, thread_id, run_a_id) is True
        assert store.is_source_deleted(ANALYST_OWNER, thread_id, run_b_id) is True
        assert service.context(ANALYST_OWNER, TARGET_QUERY).items == []
        summary_context = service.context(ANALYST_OWNER, f"合成会话 {run_b_id}").items
        assert any(
            item.tier == "episodic"
            and item.memory_id == seeded["episodic_b"]
            and item.source == f"thread:{thread_id}/run:{run_b_id}/episodic:{seeded['episodic_b']}"
            for item in summary_context
        )
        control_context = service.context(ANALYST_OWNER, CONTROL_QUERY).items
        assert any(
            item.tier == "semantic"
            and item.memory_id == seeded["control_id"]
            and item.source == seeded["control_source"]
            for item in control_context
        )

        fake_store = _FakeSessionStore(_resume_row(thread, run_b, "合成会话 beta"))
        session_service = SessionService(fake_store, object(), object(), memory_service=service)
        first_resume = session_service.resume(ANALYST_OWNER, "analyst", thread, run_b)
        assert first_resume.run_id == run_b
        assert first_resume.report is not None
        assert calls == {"has_episodic": 1, "record_session": 0}
        assert _store_snapshot(store, ANALYST_OWNER) == before
        assert service.context(ANALYST_OWNER, TARGET_QUERY).items == []
        summary_context = service.context(ANALYST_OWNER, f"合成会话 {run_b_id}").items
        assert any(
            item.tier == "episodic" and item.memory_id == seeded["episodic_b"]
            for item in summary_context
        )
        assert _store_snapshot(store, ANALYST_OWNER) == before

        second_resume = session_service.resume(ANALYST_OWNER, "analyst", thread, run_b)
        assert second_resume.run_id == run_b
        assert second_resume.report is not None
        assert calls == {"has_episodic": 2, "record_session": 0}
        assert fake_store.prepare_calls == 2
        assert _store_snapshot(store, ANALYST_OWNER) == before
        assert service.context(ANALYST_OWNER, TARGET_QUERY).items == []
        summary_context = service.context(ANALYST_OWNER, f"合成会话 {run_b_id}").items
        assert any(
            item.tier == "episodic" and item.memory_id == seeded["episodic_b"]
            for item in summary_context
        )
        control_context = service.context(ANALYST_OWNER, CONTROL_QUERY).items
        assert any(
            item.tier == "semantic" and item.memory_id == seeded["control_id"]
            for item in control_context
        )
        assert store.is_source_deleted(ANALYST_OWNER, thread_id, run_a_id) is True
        assert store.is_source_deleted(ANALYST_OWNER, thread_id, run_b_id) is True
    finally:
        store.close()

    markers = _markers(db_path)
    assert len(markers) == 2
    assert {marker["source_digest"] for marker in markers} == {
        _source_digest(ANALYST_OWNER, thread_id, run_a_id),
        _source_digest(ANALYST_OWNER, thread_id, run_b_id),
    }
    assert _reuse_digests(db_path, seeded["target_id"]) == []
