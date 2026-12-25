"""EA-021: SQLite backup and restore deletion-guard verification."""

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sqlite3

import pytest

from enterprise_rag.apps.enterprise_agent.memory import (
    MemoryService,
    SQLiteMemoryStore,
)
from enterprise_rag.apps.enterprise_agent.memory.store import MemorySourceDeletedError


OWNER_MAIN = "owner_main"
OWNER_OTHER = "owner_other"
THREAD_MAIN = "thread_main"
THREAD_OTHER = "thread_other"
RUN_A = "run_a"
RUN_B = "run_b"
RUN_C = "run_c"
RUN_OTHER = "run_other"
TARGET_KEY = "preference:response_style"
TARGET_CONTENT = "Keep replies concise."
CONTROL_KEY = "fact:duty_owner"
CONTROL_CONTENT = "Operations lead"
UNRELATED_KEY = "fact:warehouse_discrepancy"
UNRELATED_CONTENT = "Report within one day"
T0 = datetime(2026, 12, 1, 8, tzinfo=timezone.utc)
CLOCK_NOW = datetime(2026, 12, 2, 8, tzinfo=timezone.utc)

TABLES = (
    "episodic_memories",
    "semantic_memories",
    "deleted_memory_sources",
    "semantic_memory_reusers",
)


@contextmanager
def _open_memory(path: Path):
    store = SQLiteMemoryStore(path)
    try:
        yield store, MemoryService(store)
    finally:
        store.close()


def _backup_database(source_path: Path, backup_path: Path) -> None:
    source_connection = sqlite3.connect(source_path)
    backup_connection = sqlite3.connect(backup_path)
    try:
        source_connection.backup(backup_connection)
    finally:
        backup_connection.close()
        source_connection.close()


def _db_snapshot(path: Path) -> dict[str, tuple[tuple[object, ...], ...]]:
    connection = sqlite3.connect(path)
    try:
        return {
            table: tuple(
                tuple(row)
                for row in connection.execute(f"SELECT * FROM {table} ORDER BY rowid")
            )
            for table in TABLES
        }
    finally:
        connection.close()


def _table_rows(path: Path, table: str) -> tuple[tuple[object, ...], ...]:
    connection = sqlite3.connect(path)
    try:
        return tuple(
            tuple(row)
            for row in connection.execute(f"SELECT * FROM {table} ORDER BY rowid")
        )
    finally:
        connection.close()


def _target_fact() -> dict:
    return {
        "kind": "preference",
        "fact_key": TARGET_KEY,
        "content": TARGET_CONTENT,
        "confidence": 0.95,
    }


def _control_fact() -> dict:
    return {
        "kind": "fact",
        "fact_key": CONTROL_KEY,
        "content": CONTROL_CONTENT,
        "confidence": 0.9,
    }


def _unrelated_fact() -> dict:
    return {
        "kind": "fact",
        "fact_key": UNRELATED_KEY,
        "content": UNRELATED_CONTENT,
        "confidence": 0.85,
    }


def _record_session(
    service: MemoryService,
    owner_id: str,
    thread_id: str,
    run_id: str,
    facts: list[dict],
    occurred_at: datetime,
):
    return service.record_session(
        owner_id,
        thread_id,
        run_id,
        [{"role": "user", "content": f"case {run_id}"}],
        occurred_at=occurred_at,
        explicit_facts=facts,
    )


def _item_for_key(response, key: str):
    return next(item for item in response.semantic if item.fact_key == key)


def _semantic_by_key(store: SQLiteMemoryStore, owner_id: str) -> dict:
    return {
        item.fact_key: item
        for item in store.list_semantic(owner_id, include_inactive=True, now=CLOCK_NOW)
    }


def _owner_state(store: SQLiteMemoryStore, owner_id: str) -> dict:
    episodic = sorted(store.list_episodic(owner_id), key=lambda item: item.memory_id)
    semantic = sorted(
        store.list_semantic(owner_id, include_inactive=True, now=CLOCK_NOW),
        key=lambda item: item.memory_id,
    )
    return {
        "episodic": tuple(episodic),
        "semantic": tuple(semantic),
    }


def _seed_source(path: Path) -> dict:
    with _open_memory(path) as (store, service):
        created_a = _record_session(
            service,
            OWNER_MAIN,
            THREAD_MAIN,
            RUN_A,
            [_target_fact(), _control_fact()],
            T0,
        )
        created_b = _record_session(
            service,
            OWNER_MAIN,
            THREAD_MAIN,
            RUN_B,
            [_target_fact()],
            T0 + timedelta(minutes=1),
        )
        created_other = _record_session(
            service,
            OWNER_OTHER,
            THREAD_OTHER,
            RUN_OTHER,
            [_target_fact(), _unrelated_fact()],
            T0 + timedelta(minutes=2),
        )

        target_a = _item_for_key(created_a, TARGET_KEY)
        target_b = _item_for_key(created_b, TARGET_KEY)
        other_target = _item_for_key(created_other, TARGET_KEY)
        other_unrelated = _item_for_key(created_other, UNRELATED_KEY)

        assert target_b.memory_id == target_a.memory_id
        assert target_b.thread_id == target_a.thread_id == THREAD_MAIN
        assert target_b.run_id == target_a.run_id == RUN_A
        assert other_target.memory_id != target_a.memory_id
        assert other_target.content == TARGET_CONTENT
        assert other_unrelated.content == UNRELATED_CONTENT
        assert store.is_source_deleted(OWNER_MAIN, THREAD_MAIN, RUN_A) is False
        assert store.is_source_deleted(OWNER_MAIN, THREAD_MAIN, RUN_B) is False
        assert store.is_source_deleted(OWNER_OTHER, THREAD_OTHER, RUN_OTHER) is False

        return {
            "target_id": target_a.memory_id,
            "main_control": _semantic_by_key(store, OWNER_MAIN)[CONTROL_KEY],
            "other_state": _owner_state(store, OWNER_OTHER),
        }


def _assert_controls_unchanged(store: SQLiteMemoryStore, seed: dict) -> None:
    main_semantic = _semantic_by_key(store, OWNER_MAIN)
    assert main_semantic[CONTROL_KEY] == seed["main_control"]
    assert _owner_state(store, OWNER_OTHER) == seed["other_state"]
    other_semantic = _semantic_by_key(store, OWNER_OTHER)
    assert other_semantic[TARGET_KEY].content == TARGET_CONTENT
    assert other_semantic[UNRELATED_KEY].content == UNRELATED_CONTENT


def _assert_old_replays_rejected(
    store: SQLiteMemoryStore,
    service: MemoryService,
    target_id: str,
) -> None:
    for run_id in (RUN_A, RUN_B):
        before = _db_snapshot(Path(store.path))
        with pytest.raises(MemorySourceDeletedError, match="deleted"):
            _record_session(
                service,
                OWNER_MAIN,
                THREAD_MAIN,
                run_id,
                [_target_fact()],
                T0 + timedelta(minutes=3),
            )
        assert _db_snapshot(Path(store.path)) == before
        assert store.get(OWNER_MAIN, target_id) is None


def test_before_delete_backup_is_stale_and_requires_delete_after_restore(tmp_path):
    source_path = tmp_path / "source.sqlite3"
    backup_path = tmp_path / "before_del.sqlite3"
    seed = _seed_source(source_path)
    source_before_delete = _db_snapshot(source_path)

    _backup_database(source_path, backup_path)
    assert backup_path.is_file()
    assert backup_path.resolve() != source_path.resolve()
    assert _db_snapshot(backup_path) == source_before_delete

    with _open_memory(source_path) as (store, service):
        assert store.delete(OWNER_MAIN, seed["target_id"]) is True
        assert store.is_source_deleted(OWNER_MAIN, THREAD_MAIN, RUN_A) is True
        assert store.is_source_deleted(OWNER_MAIN, THREAD_MAIN, RUN_B) is True
        _assert_old_replays_rejected(store, service, seed["target_id"])

    source_after_delete = _db_snapshot(source_path)

    with _open_memory(backup_path) as (store, service):
        assert store.get(OWNER_MAIN, seed["target_id"]) is not None
        assert _semantic_by_key(store, OWNER_MAIN)[TARGET_KEY].active is True
        assert store.is_source_deleted(OWNER_MAIN, THREAD_MAIN, RUN_A) is False
        assert store.is_source_deleted(OWNER_MAIN, THREAD_MAIN, RUN_B) is False
        assert _table_rows(backup_path, "deleted_memory_sources") == ()
        _assert_controls_unchanged(store, seed)

        restored_before_replay = _db_snapshot(backup_path)
        for run_id in (RUN_A, RUN_B):
            _record_session(
                service,
                OWNER_MAIN,
                THREAD_MAIN,
                run_id,
                [_target_fact()],
                T0 + timedelta(minutes=4),
            )
        assert _db_snapshot(backup_path) == restored_before_replay

        assert store.delete(OWNER_MAIN, seed["target_id"]) is True
        assert store.is_source_deleted(OWNER_MAIN, THREAD_MAIN, RUN_A) is True
        assert store.is_source_deleted(OWNER_MAIN, THREAD_MAIN, RUN_B) is True
        assert len(_table_rows(backup_path, "deleted_memory_sources")) == 2
        _assert_old_replays_rejected(store, service, seed["target_id"])
        _assert_controls_unchanged(store, seed)

    assert _db_snapshot(source_path) == source_after_delete


def test_after_delete_backup_preserves_guard_and_allows_new_source(tmp_path):
    source_path = tmp_path / "source.sqlite3"
    backup_path = tmp_path / "after_del.sqlite3"
    seed = _seed_source(source_path)

    with _open_memory(source_path) as (store, service):
        assert store.delete(OWNER_MAIN, seed["target_id"]) is True
        assert len(_table_rows(source_path, "deleted_memory_sources")) == 2
        _assert_old_replays_rejected(store, service, seed["target_id"])

    source_after_delete = _db_snapshot(source_path)
    _backup_database(source_path, backup_path)
    assert backup_path.is_file()
    assert backup_path.resolve() != source_path.resolve()
    assert _db_snapshot(backup_path) == source_after_delete

    with _open_memory(backup_path) as (store, service):
        assert store.get(OWNER_MAIN, seed["target_id"]) is None
        assert TARGET_KEY not in _semantic_by_key(store, OWNER_MAIN)
        assert store.is_source_deleted(OWNER_MAIN, THREAD_MAIN, RUN_A) is True
        assert store.is_source_deleted(OWNER_MAIN, THREAD_MAIN, RUN_B) is True
        assert store.is_source_deleted(OWNER_MAIN, THREAD_MAIN, RUN_C) is False
        assert store.is_source_deleted(OWNER_OTHER, THREAD_OTHER, RUN_OTHER) is False
        assert len(_table_rows(backup_path, "deleted_memory_sources")) == 2
        assert _table_rows(backup_path, "semantic_memory_reusers") == ()
        _assert_controls_unchanged(store, seed)

        _assert_old_replays_rejected(store, service, seed["target_id"])
        _assert_controls_unchanged(store, seed)

        created_c = _record_session(
            service,
            OWNER_MAIN,
            THREAD_MAIN,
            RUN_C,
            [_target_fact()],
            T0 + timedelta(minutes=5),
        )
        target_c = _item_for_key(created_c, TARGET_KEY)
        assert target_c.memory_id != seed["target_id"]
        assert target_c.thread_id == THREAD_MAIN
        assert target_c.run_id == RUN_C
        assert target_c.content == TARGET_CONTENT
        assert target_c.active is True
        assert store.is_source_deleted(OWNER_MAIN, THREAD_MAIN, RUN_C) is False
        assert len(_table_rows(backup_path, "deleted_memory_sources")) == 2
        assert _table_rows(backup_path, "semantic_memory_reusers") == ()
        _assert_controls_unchanged(store, seed)

    with _open_memory(backup_path) as (store, _):
        restored_target = _semantic_by_key(store, OWNER_MAIN)[TARGET_KEY]
        assert restored_target.memory_id == target_c.memory_id
        assert restored_target.run_id == RUN_C
        assert restored_target.active is True
        assert store.is_source_deleted(OWNER_MAIN, THREAD_MAIN, RUN_A) is True
        assert store.is_source_deleted(OWNER_MAIN, THREAD_MAIN, RUN_B) is True
        assert store.is_source_deleted(OWNER_MAIN, THREAD_MAIN, RUN_C) is False
        _assert_controls_unchanged(store, seed)

    assert _db_snapshot(source_path) == source_after_delete
    with _open_memory(source_path) as (store, _):
        assert TARGET_KEY not in _semantic_by_key(store, OWNER_MAIN)
        assert _table_rows(source_path, "semantic_memory_reusers") == ()
        assert store.is_source_deleted(OWNER_MAIN, THREAD_MAIN, RUN_A) is True
        assert store.is_source_deleted(OWNER_MAIN, THREAD_MAIN, RUN_B) is True
        assert store.is_source_deleted(OWNER_MAIN, THREAD_MAIN, RUN_C) is False
        _assert_controls_unchanged(store, seed)
