from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys

from fastapi.testclient import TestClient

from enterprise_rag.apps.enterprise_agent.api import create_enterprise_app
from enterprise_rag.apps.enterprise_agent.memory import MemoryService, SQLiteMemoryStore
from enterprise_rag.config import Settings


OWNER_A = "synthetic-memory-owner-alpha"
OWNER_B = "synthetic-memory-owner-beta"
PROCESS_OWNER = "synthetic-process-owner"
T0 = datetime(2026, 6, 1, 9, tzinfo=timezone.utc)
T1 = datetime(2026, 6, 2, 9, tzinfo=timezone.utc)
T2 = datetime(2026, 6, 3, 9, tzinfo=timezone.utc)

ANALYST_TOKEN = "memory-reopen-analyst-fixture-token-0001"
VIEWER_TOKEN = "memory-reopen-viewer-fixture-token-00001"
ROOT = Path(__file__).resolve().parents[2]


def _open_memory(path: Path, *, working_loader=None) -> tuple[SQLiteMemoryStore, MemoryService]:
    store = SQLiteMemoryStore(path)
    return store, MemoryService(store, working_loader=working_loader)


def _memory_app(db_path: Path):
    settings = Settings(
        _env_file=None,
        database_url="postgresql://unused",
        app_id="memory-reopen-test",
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


def _child_env() -> dict[str, str]:
    env = os.environ.copy()
    source = str(ROOT / "src")
    current = env.get("PYTHONPATH")
    env["PYTHONPATH"] = f"{source}{os.pathsep}{current}" if current else source
    return env


def _run_child(code: str, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-c", code, *args],
        cwd=ROOT,
        env=_child_env(),
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )


def test_reopen_restores_episodic_and_semantic_sources(tmp_path):
    db_path = tmp_path / "memory-source.sqlite3"
    store, service = _open_memory(db_path)
    try:
        created = service.record_session(
            OWNER_A,
            "thread-source",
            "run-source",
            [{"role": "user", "content": "请记住：以后回答风格是简洁。"}],
            occurred_at=T0,
        )
        episodic_id = created.episodic.memory_id
        semantic_id = created.semantic[0].memory_id
    finally:
        store.close()

    assert db_path.is_file()

    store, service = _open_memory(db_path)
    try:
        episodic = store.list_episodic(OWNER_A)
        semantic = store.list_semantic(OWNER_A, now=T2)
        assert len(episodic) == 1
        assert len(semantic) == 1

        episode = episodic[0]
        assert episode.memory_id == episodic_id
        assert episode.tier == "episodic"
        assert episode.occurred_at == T0
        assert episode.source == f"thread:thread-source/run:run-source/episodic:{episodic_id}"
        assert episode.source_session == "thread-source/run-source"
        assert "请记住" in episode.content

        fact = semantic[0]
        assert fact.memory_id == semantic_id
        assert fact.tier == "semantic"
        assert fact.fact_key == "preference:response_style"
        assert fact.kind == "preference"
        assert fact.confidence == 0.95
        assert fact.active is True
        assert fact.occurred_at == T0
        assert fact.source == f"thread:thread-source/run:run-source/semantic:{semantic_id}"
        assert fact.source_session == "thread-source/run-source"
        assert "简洁" in fact.content

        context = service.context(OWNER_A, "我之前偏好的回答风格是什么？")
        assert any(item.memory_id == semantic_id and item.source == fact.source for item in context.items)
        assert all(item.source for item in context.items)
    finally:
        store.close()


def test_reopen_retains_conflict_history_and_injects_effective_value(tmp_path):
    db_path = tmp_path / "memory-conflict.sqlite3"
    store, service = _open_memory(db_path)
    try:
        first = service.record_session(
            OWNER_A,
            "thread-first",
            "run-first",
            [{"role": "user", "content": "请记住：以后回答风格是简洁。"}],
            occurred_at=T0,
        )
        second = service.record_session(
            OWNER_A,
            "thread-second",
            "run-second",
            [{"role": "user", "content": "我更喜欢详细回答。"}],
            occurred_at=T1,
        )
        old_id = first.semantic[0].memory_id
        new_id = second.semantic[0].memory_id
    finally:
        store.close()

    store, service = _open_memory(db_path)
    try:
        all_facts = store.list_semantic(OWNER_A, include_inactive=True, now=T2)
        active = [item for item in all_facts if item.active]
        inactive = [item for item in all_facts if not item.active]
        assert len(all_facts) == 2
        assert [item.memory_id for item in active] == [new_id]
        assert [item.memory_id for item in inactive] == [old_id]

        effective = active[0]
        history = inactive[0]
        assert "详细" in effective.content
        assert effective.supersedes == old_id
        assert effective.source.startswith("thread:thread-second/run:run-second/semantic:")
        assert "简洁" in history.content
        assert history.superseded_by == new_id
        assert history.invalidation_reason == "superseded"
        assert history.source.startswith("thread:thread-first/run:run-first/semantic:")
        assert store.get(OWNER_A, old_id) is not None

        context = service.context(OWNER_A, "我之前偏好的回答风格是什么？")
        assert any(item.memory_id == new_id and "详细" in item.content for item in context.items)
        assert all("简洁" not in item.content for item in context.items)
    finally:
        store.close()


def test_reopen_expires_stale_fact_and_does_not_inject_it(tmp_path):
    db_path = tmp_path / "memory-expiry.sqlite3"
    occurred = datetime(2019, 12, 31, 9, tzinfo=timezone.utc)
    valid_until = datetime(2020, 1, 1, 0, tzinfo=timezone.utc)
    store, service = _open_memory(db_path)
    try:
        created = service.record_session(
            OWNER_A,
            "thread-expiry",
            "run-expiry",
            [{"role": "user", "content": "合成过期事实测试。"}],
            occurred_at=occurred,
            explicit_facts=[{
                "kind": "fact",
                "fact_key": "fact:duty_owner",
                "content": "仓库值班负责人是张敏",
                "confidence": 0.9,
                "valid_until": valid_until,
            }],
        )
        fact_id = created.semantic[0].memory_id
        assert created.semantic[0].active is True
    finally:
        store.close()

    store, service = _open_memory(db_path)
    try:
        retained = store.list_semantic(OWNER_A, include_inactive=True, now=T2)
        assert len(retained) == 1
        expired = retained[0]
        assert expired.memory_id == fact_id
        assert expired.active is False
        assert expired.invalidation_reason == "expired"
        assert expired.valid_until == valid_until
        assert expired.source.startswith("thread:thread-expiry/run:run-expiry/semantic:")
        assert store.list_semantic(OWNER_A, now=T2) == []
        assert service.context(OWNER_A, "仓库值班负责人是谁？").items == []
    finally:
        store.close()


def test_reopen_preserves_cross_owner_read_context_and_delete_isolation(tmp_path):
    db_path = tmp_path / "memory-isolation.sqlite3"
    store, service = _open_memory(db_path)
    try:
        first = service.record_session(
            OWNER_A,
            "thread-alpha",
            "run-alpha",
            [{"role": "user", "content": "请记住：以后回答风格是简洁。"}],
            occurred_at=T0,
        )
        second = service.record_session(
            OWNER_B,
            "thread-beta",
            "run-beta",
            [{"role": "user", "content": "请记住：以后回答风格是详细。"}],
            occurred_at=T0,
        )
        alpha_episodic_id = first.episodic.memory_id
        alpha_semantic_id = first.semantic[0].memory_id
        beta_episodic_id = second.episodic.memory_id
        beta_semantic_id = second.semantic[0].memory_id
    finally:
        store.close()

    store, service = _open_memory(db_path)
    try:
        assert [item.memory_id for item in store.list_episodic(OWNER_A)] == [alpha_episodic_id]
        assert [item.memory_id for item in store.list_episodic(OWNER_B)] == [beta_episodic_id]
        assert [item.memory_id for item in store.list_semantic(OWNER_A, now=T2)] == [alpha_semantic_id]
        assert [item.memory_id for item in store.list_semantic(OWNER_B, now=T2)] == [beta_semantic_id]

        alpha_context = service.context(OWNER_A, "我之前偏好的回答风格是什么？")
        beta_context = service.context(OWNER_B, "我之前偏好的回答风格是什么？")
        assert any(item.memory_id == alpha_semantic_id and "简洁" in item.content for item in alpha_context.items)
        assert all(item.memory_id != beta_semantic_id for item in alpha_context.items)
        assert any(item.memory_id == beta_semantic_id and "详细" in item.content for item in beta_context.items)
        assert all(item.memory_id != alpha_semantic_id for item in beta_context.items)

        assert store.get(OWNER_B, alpha_episodic_id) is None
        assert store.get(OWNER_B, alpha_semantic_id) is None
        assert store.delete(OWNER_B, alpha_episodic_id) is False
        assert store.delete(OWNER_B, alpha_semantic_id) is False
        assert store.get(OWNER_A, alpha_episodic_id) is not None
        assert store.get(OWNER_A, alpha_semantic_id) is not None
        assert store.get(OWNER_B, beta_semantic_id) is not None
    finally:
        store.close()


def test_reopen_duplicate_session_and_fact_writes_are_idempotent(tmp_path):
    db_path = tmp_path / "memory-idempotency.sqlite3"
    messages = [{"role": "user", "content": "请记住：以后回答风格是简洁。"}]
    store, service = _open_memory(db_path)
    try:
        first = service.record_session(
            OWNER_A, "thread-retry", "run-retry", messages, occurred_at=T0,
        )
        episodic_id = first.episodic.memory_id
        semantic_id = first.semantic[0].memory_id
    finally:
        store.close()

    store, service = _open_memory(db_path)
    try:
        replay = service.record_session(
            OWNER_A, "thread-retry", "run-retry", messages, occurred_at=T0,
        )
        assert replay.episodic.memory_id == episodic_id
        assert replay.semantic[0].memory_id == semantic_id
        assert len(store.list_episodic(OWNER_A)) == 1
        assert len(store.list_semantic(OWNER_A, include_inactive=True, now=T2)) == 1

        same_fact_other_session = service.record_session(
            OWNER_A, "thread-other", "run-other", messages, occurred_at=T0,
        )
        assert same_fact_other_session.episodic.memory_id != episodic_id
        assert same_fact_other_session.semantic[0].memory_id == semantic_id
        assert len(store.list_episodic(OWNER_A)) == 2
        assert len(store.list_semantic(OWNER_A, include_inactive=True, now=T2)) == 1
    finally:
        store.close()


def test_deleted_persistent_memory_does_not_reappear_after_reopen(tmp_path):
    db_path = tmp_path / "memory-delete.sqlite3"
    store, service = _open_memory(db_path)
    try:
        created = service.record_session(
            OWNER_A,
            "thread-delete",
            "run-delete",
            [{"role": "user", "content": "请记住：以后回答风格是简洁。"}],
            occurred_at=T0,
        )
        episodic_id = created.episodic.memory_id
        semantic_id = created.semantic[0].memory_id
    finally:
        store.close()

    store, service = _open_memory(db_path)
    try:
        assert store.delete(OWNER_A, semantic_id) is True
        assert store.delete(OWNER_A, episodic_id) is True
        assert store.get(OWNER_A, semantic_id) is None
        assert store.get(OWNER_A, episodic_id) is None
    finally:
        store.close()

    store, service = _open_memory(db_path)
    try:
        assert store.list_episodic(OWNER_A) == []
        assert store.list_semantic(OWNER_A, include_inactive=True, now=T2) == []
        assert store.get(OWNER_A, semantic_id) is None
        assert store.get(OWNER_A, episodic_id) is None
        assert service.context(OWNER_A, "回答风格是什么？").items == []
    finally:
        store.close()


def test_working_memory_is_separate_from_reopened_persistent_layers(tmp_path):
    db_path = tmp_path / "memory-working.sqlite3"
    working_rows = [{
        "run_id": "live-run",
        "status": "running",
        "started_at": T0.isoformat(),
        "task": {"kind": "inventory", "question": "当前会话检查华东库存"},
    }]

    def working_loader(owner_id: str, thread_id: str) -> list[dict]:
        if owner_id == OWNER_A and thread_id == "thread-live":
            return working_rows
        return []

    store, service = _open_memory(db_path, working_loader=working_loader)
    try:
        service.record_session(
            OWNER_A,
            "thread-live",
            "persistent-run",
            [{"role": "user", "content": "请记住：以后回答风格是简洁。"}],
            occurred_at=T0,
        )
        before = service.list_memories(OWNER_A, thread_id="thread-live")
        assert len(before.working) == 1
        assert before.working[0].source == "thread:thread-live/run:live-run/working"
        assert "当前会话检查华东库存" in before.working[0].content
        assert len(before.episodic) == 1
        assert len(before.semantic) == 1
        before_context = service.context(
            OWNER_A, "当前会话检查华东库存", thread_id="thread-live",
        )
        assert [item.tier for item in before_context.items] == ["working"]
    finally:
        store.close()

    store, service = _open_memory(db_path)
    try:
        after = service.list_memories(OWNER_A, thread_id="thread-live")
        assert after.working == []
        assert len(after.episodic) == 1
        assert len(after.semantic) == 1
        assert service.context(
            OWNER_A, "当前会话检查华东库存", thread_id="thread-live",
        ).items == []
    finally:
        store.close()


def test_independent_process_reopen_restores_persistent_memory(tmp_path):
    db_path = tmp_path / "memory-process.sqlite3"
    writer = """
import json
from datetime import datetime, timezone
import sys
from enterprise_rag.apps.enterprise_agent.memory import MemoryService, SQLiteMemoryStore

store = SQLiteMemoryStore(sys.argv[1])
try:
    result = MemoryService(store).record_session(
        sys.argv[2],
        "process-thread",
        "process-run",
        [{"role": "user", "content": "请记住：以后回答风格是简洁。"}],
        occurred_at=datetime(2026, 6, 1, 9, tzinfo=timezone.utc),
    )
    print(json.dumps({
        "episodic_id": result.episodic.memory_id,
        "semantic_id": result.semantic[0].memory_id,
    }, ensure_ascii=False))
finally:
    store.close()
"""
    reader = """
import json
import sys
from enterprise_rag.apps.enterprise_agent.memory import MemoryService, SQLiteMemoryStore

store = SQLiteMemoryStore(sys.argv[1])
try:
    owner = sys.argv[2]
    episodic = store.list_episodic(owner)
    semantic = store.list_semantic(owner, include_inactive=True)
    context = MemoryService(store).context(owner, "我之前偏好的回答风格是什么？")
    print(json.dumps({
        "episodic": [{
            "memory_id": item.memory_id,
            "source": item.source,
            "content": item.content,
        } for item in episodic],
        "semantic": [{
            "memory_id": item.memory_id,
            "source": item.source,
            "content": item.content,
            "fact_key": item.fact_key,
            "active": item.active,
        } for item in semantic],
        "context": [{
            "memory_id": item.memory_id,
            "source": item.source,
            "content": item.content,
            "tier": item.tier,
        } for item in context.items],
    }, ensure_ascii=False))
finally:
    store.close()
"""

    written = json.loads(_run_child(writer, str(db_path), PROCESS_OWNER).stdout)
    reopened = json.loads(_run_child(reader, str(db_path), PROCESS_OWNER).stdout)

    assert [item["memory_id"] for item in reopened["episodic"]] == [written["episodic_id"]]
    assert reopened["episodic"][0]["source"] == (
        f"thread:process-thread/run:process-run/episodic:{written['episodic_id']}"
    )
    assert [item["memory_id"] for item in reopened["semantic"]] == [written["semantic_id"]]
    assert reopened["semantic"][0]["source"] == (
        f"thread:process-thread/run:process-run/semantic:{written['semantic_id']}"
    )
    assert reopened["semantic"][0]["fact_key"] == "preference:response_style"
    assert reopened["semantic"][0]["active"] is True
    assert any(
        item["memory_id"] == written["semantic_id"]
        and item["tier"] == "semantic"
        and item["source"] == reopened["semantic"][0]["source"]
        for item in reopened["context"]
    )


def test_api_shutdown_and_reopen_keep_owner_scope_and_deletions(tmp_path):
    db_path = tmp_path / "memory-api.sqlite3"
    analyst = {"Authorization": f"Bearer {ANALYST_TOKEN}"}
    viewer = {"Authorization": f"Bearer {VIEWER_TOKEN}"}

    with TestClient(_memory_app(db_path)) as client:
        created = client.post("/agent/memories/sessions", headers=analyst, json={
            "thread_id": "api-reopen-thread",
            "run_id": "api-reopen-run",
            "occurred_at": T0.isoformat(),
            "messages": [{"role": "user", "content": "请记住：以后回答风格是简洁。"}],
        })
        assert created.status_code == 201, created.text
        payload = created.json()
        episodic_id = payload["episodic"]["memory_id"]
        semantic_id = payload["semantic"][0]["memory_id"]

    with TestClient(_memory_app(db_path)) as client:
        listed = client.get("/agent/memories", headers=analyst)
        assert listed.status_code == 200
        assert [item["memory_id"] for item in listed.json()["episodic"]] == [episodic_id]
        assert [item["memory_id"] for item in listed.json()["semantic"]] == [semantic_id]
        assert listed.json()["working"] == []

        context = client.get(
            "/agent/memories/context",
            headers=analyst,
            params={"query": "我之前偏好的回答风格是什么？"},
        )
        assert context.status_code == 200
        assert any(item["memory_id"] == semantic_id for item in context.json()["items"])
        assert all(item["source"] for item in context.json()["items"])

        assert client.get("/agent/memories", headers=viewer).json()["episodic"] == []
        assert client.get("/agent/memories", headers=viewer).json()["semantic"] == []
        assert client.get(f"/agent/memories/{semantic_id}", headers=viewer).status_code == 404
        assert client.delete(f"/agent/memories/{semantic_id}", headers=viewer).status_code == 404
        assert client.delete(f"/agent/memories/{episodic_id}", headers=viewer).status_code == 404
        assert client.get(f"/agent/memories/{semantic_id}", headers=analyst).status_code == 200

        assert client.delete(f"/agent/memories/{semantic_id}", headers=analyst).status_code == 204
        assert client.delete(f"/agent/memories/{episodic_id}", headers=analyst).status_code == 204

    with TestClient(_memory_app(db_path)) as client:
        listed = client.get("/agent/memories", headers=analyst).json()
        assert listed["episodic"] == []
        assert listed["semantic"] == []
        assert client.get(f"/agent/memories/{semantic_id}", headers=analyst).status_code == 404
        assert client.get(f"/agent/memories/{episodic_id}", headers=analyst).status_code == 404
        assert client.get(
            "/agent/memories/context",
            headers=analyst,
            params={"query": "回答风格是什么？"},
        ).json()["items"] == []
