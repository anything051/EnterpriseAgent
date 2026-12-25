"""Two-connection SQLite transaction visibility and write-contention checks."""

from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
import sqlite3
import threading
import traceback

from fastapi.testclient import TestClient
import pytest

from enterprise_rag.apps.enterprise_agent.api import create_enterprise_app
from enterprise_rag.apps.enterprise_agent.memory import FactCandidate, SQLiteMemoryStore
from enterprise_rag.apps.enterprise_agent.memory.store import MemorySourceDeletedError
from enterprise_rag.config import Settings


API_TOKEN = "contention_analyst_token_0001"
VIEWER_TOKEN = "contention_viewer_token_0001"
OWNER_ALPHA = sha256(
    b"enterprise-thread-v1\0analyst\0" + API_TOKEN.encode()
).hexdigest()
OWNER_BETA = "synthetic_contention_owner_beta"

THREAD = "thread_contention"
RUN_BASELINE = "run_baseline"
RUN_PENDING = "run_pending"
RUN_A = "run_a"
RUN_B = "run_b"
RUN_OTHER = "run_other"

T0 = datetime(2026, 6, 1, 9, tzinfo=timezone.utc)
TARGET_KEY = "preference:style"
TARGET_CONTENT = "concise"
SECOND_KEY = "fact:region"
SECOND_CONTENT = "east"
CONTROL_KEY = "identity:name"
CONTROL_CONTENT = "Alice"

WAIT_SECONDS = 5.0
JOIN_SECONDS = 10.0


class InjectedFault(RuntimeError):
    """Controlled failure used to force a transaction rollback."""


class EventLog:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._items: list[str] = []

    def add(self, item: str) -> None:
        with self._lock:
            self._items.append(item)

    def snapshot(self) -> list[str]:
        with self._lock:
            return list(self._items)


class Worker:
    def __init__(self, target) -> None:
        self.result = None
        self.error: BaseException | None = None
        self.error_traceback: str | None = None
        self.finished = threading.Event()
        self._target = target
        self._thread = threading.Thread(target=self._run, daemon=True)

    def _run(self) -> None:
        try:
            self.result = self._target()
        except Exception as error:
            self.error = error
            self.error_traceback = traceback.format_exc()
        finally:
            self.finished.set()

    def start(self) -> "Worker":
        self._thread.start()
        return self

    def join(self, timeout: float = JOIN_SECONDS) -> None:
        self._thread.join(timeout)
        if self._thread.is_alive():
            raise AssertionError("worker did not finish before the join deadline")


class BeginImmediateProbe:
    """Emit one event when the connection submits BEGIN IMMEDIATE to SQLite."""

    def __init__(self, events: EventLog, event_name: str) -> None:
        self._events = events
        self._event_name = event_name
        self.reached = threading.Event()

    def on_sql(self, statement: str) -> None:
        if self.reached.is_set():
            return
        if statement.strip().upper() == "BEGIN IMMEDIATE":
            self._events.add(self._event_name)
            self.reached.set()


@contextmanager
def _trace_begin_immediate(connection, events: EventLog, event_name: str):
    probe = BeginImmediateProbe(events, event_name)
    connection.set_trace_callback(probe.on_sql)
    try:
        yield probe
    finally:
        connection.set_trace_callback(None)


def _assert_second_begin_reached_while_first_holds(
    first_store: SQLiteMemoryStore,
    second_store: SQLiteMemoryStore,
    reached: threading.Event,
    second_worker: Worker,
    label: str,
) -> None:
    assert reached.wait(WAIT_SECONDS), (
        f"{label}: second connection did not submit BEGIN IMMEDIATE to SQLite"
    )
    assert first_store._conn.in_transaction is True, (
        f"{label}: first connection no longer holds a write transaction"
    )
    assert second_store._conn.in_transaction is False, (
        f"{label}: second connection already entered a transaction"
    )
    assert not second_worker.finished.is_set(), (
        f"{label}: second worker finished before the first transaction was released"
    )


def _fact(key: str, content: str, *, kind: str = "fact") -> FactCandidate:
    return FactCandidate(kind=kind, fact_key=key, content=content, confidence=0.9)


def _target_fact() -> FactCandidate:
    return _fact(TARGET_KEY, TARGET_CONTENT, kind="preference")


def _control_fact() -> FactCandidate:
    return _fact(CONTROL_KEY, CONTROL_CONTENT)


def _second_fact() -> FactCandidate:
    return _fact(SECOND_KEY, SECOND_CONTENT)


def _raw_episodic(connection: sqlite3.Connection, owner: str) -> tuple[tuple, ...]:
    rows = connection.execute(
        "SELECT memory_id,thread_id,run_id,summary,occurred_at,created_at,turn_count "
        "FROM episodic_memories WHERE owner_id=? ORDER BY memory_id",
        (owner,),
    ).fetchall()
    return tuple(tuple(row) for row in rows)


def _raw_semantic(connection: sqlite3.Connection, owner: str) -> tuple[tuple, ...]:
    rows = connection.execute(
        "SELECT memory_id,fact_key,kind,content,confidence,active,source_thread_id,source_run_id,"
        "occurred_at,created_at,valid_until,supersedes,superseded_by,invalidation_reason "
        "FROM semantic_memories WHERE owner_id=? ORDER BY memory_id",
        (owner,),
    ).fetchall()
    return tuple(tuple(row) for row in rows)


def _raw_owner_snapshot(connection: sqlite3.Connection, owner: str) -> dict[str, tuple]:
    return {
        "episodic": _raw_episodic(connection, owner),
        "semantic": _raw_semantic(connection, owner),
    }


def _semantic_rows_for_key(
    connection: sqlite3.Connection, owner: str, key: str,
) -> tuple[tuple, ...]:
    rows = connection.execute(
        "SELECT memory_id,fact_key,kind,content,confidence,active,source_thread_id,source_run_id,"
        "occurred_at,created_at,valid_until,supersedes,superseded_by,invalidation_reason "
        "FROM semantic_memories WHERE owner_id=? AND fact_key=? ORDER BY memory_id",
        (owner, key),
    ).fetchall()
    return tuple(tuple(row) for row in rows)


def _markers(connection: sqlite3.Connection) -> set[str]:
    rows = connection.execute("SELECT source_digest FROM deleted_memory_sources").fetchall()
    return {row["source_digest"] for row in rows}


def _reuser_digests(connection: sqlite3.Connection, memory_id: str) -> set[str]:
    rows = connection.execute(
        "SELECT source_digest FROM semantic_memory_reusers WHERE memory_id=?",
        (memory_id,),
    ).fetchall()
    return {row["source_digest"] for row in rows}


def _reuser_count(connection: sqlite3.Connection) -> int:
    return connection.execute("SELECT COUNT(*) FROM semantic_memory_reusers").fetchone()[0]


def _reopened_snapshot(db_path, owner: str) -> dict[str, tuple]:
    store = SQLiteMemoryStore(db_path)
    try:
        return _raw_owner_snapshot(store._conn, owner)
    finally:
        store.close()


def _seed_shared_source(db_path) -> dict:
    store = SQLiteMemoryStore(db_path)
    try:
        _, alpha_semantic = store.record_session(
            OWNER_ALPHA, THREAD, RUN_A, "summary A", T0, T0, 1,
            [_target_fact(), _control_fact()],
        )
        _, beta_semantic = store.record_session(
            OWNER_ALPHA, THREAD, RUN_B, "summary B", T0, T0, 1,
            [_target_fact()],
        )
        _, other_semantic = store.record_session(
            OWNER_BETA, THREAD, RUN_OTHER, "summary other", T0, T0, 1,
            [_target_fact(), _control_fact()],
        )
        target_id = next(
            item.memory_id for item, _ in alpha_semantic if item.fact_key == TARGET_KEY
        )
        assert next(
            item.memory_id for item, _ in beta_semantic if item.fact_key == TARGET_KEY
        ) == target_id
        assert next(
            item.memory_id for item, _ in other_semantic if item.fact_key == TARGET_KEY
        ) != target_id

        connection = store._conn
        expected_reusers = {
            SQLiteMemoryStore._source_digest(OWNER_ALPHA, THREAD, RUN_B),
        }
        assert _reuser_digests(connection, target_id) == expected_reusers
        assert _markers(connection) == set()
        return {
            "target_id": target_id,
            "expected_reusers": expected_reusers,
            "expected_markers": {
                SQLiteMemoryStore._source_digest(OWNER_ALPHA, THREAD, RUN_A),
                SQLiteMemoryStore._source_digest(OWNER_ALPHA, THREAD, RUN_B),
            },
            "alpha_episodic_before": _raw_episodic(connection, OWNER_ALPHA),
            "alpha_target_before": _semantic_rows_for_key(
                connection, OWNER_ALPHA, TARGET_KEY,
            ),
            "alpha_control_before": _semantic_rows_for_key(
                connection, OWNER_ALPHA, CONTROL_KEY,
            ),
            "other_snapshot_before": _raw_owner_snapshot(connection, OWNER_BETA),
        }
    finally:
        store.close()


def _assert_deleted_state(connection: sqlite3.Connection, seed: dict) -> None:
    target_id = seed["target_id"]
    assert _semantic_rows_for_key(connection, OWNER_ALPHA, TARGET_KEY) == ()
    assert _semantic_rows_for_key(
        connection, OWNER_ALPHA, CONTROL_KEY,
    ) == seed["alpha_control_before"]
    assert _raw_episodic(connection, OWNER_ALPHA) == seed["alpha_episodic_before"]
    assert _markers(connection) == seed["expected_markers"]
    assert _reuser_digests(connection, target_id) == set()
    assert _reuser_count(connection) == 0
    assert _raw_owner_snapshot(connection, OWNER_BETA) == seed["other_snapshot_before"]


def _assert_rollback_state(connection: sqlite3.Connection, seed: dict) -> None:
    target_id = seed["target_id"]
    assert _semantic_rows_for_key(
        connection, OWNER_ALPHA, TARGET_KEY,
    ) == seed["alpha_target_before"]
    assert _semantic_rows_for_key(
        connection, OWNER_ALPHA, CONTROL_KEY,
    ) == seed["alpha_control_before"]
    assert _raw_episodic(connection, OWNER_ALPHA) == seed["alpha_episodic_before"]
    assert _markers(connection) == set()
    assert _reuser_digests(connection, target_id) == seed["expected_reusers"]
    assert _reuser_count(connection) == 1
    assert _raw_owner_snapshot(connection, OWNER_BETA) == seed["other_snapshot_before"]


def _memory_app(db_path):
    settings = Settings(
        _env_file=None,
        database_url="postgresql://unused",
        app_id="memory-contention-test",
        collection_tokens={"operator": API_TOKEN},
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
        analyst_token=API_TOKEN,
        viewer_token=VIEWER_TOKEN,
        enable_sessions=False,
        include_policy=False,
        memory_db_path=db_path,
    )


def _assert_api_replay_conflict(db_path) -> None:
    with TestClient(_memory_app(db_path)) as client:
        response = client.post(
            "/agent/memories/sessions",
            headers={"Authorization": f"Bearer {API_TOKEN}"},
            json={
                "thread_id": THREAD,
                "run_id": RUN_B,
                "occurred_at": T0.isoformat(),
                "messages": [{"role": "user", "content": "synthetic contention replay"}],
                "facts": [{
                    "kind": "preference",
                    "fact_key": TARGET_KEY,
                    "content": TARGET_CONTENT,
                    "confidence": 0.9,
                }],
            },
        )
    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "memory_source_deleted"


def _join_workers(workers: list[Worker]) -> None:
    for worker in workers:
        worker.join()


@pytest.mark.parametrize("outcome", ["commit", "rollback"])
def test_transaction_visibility_between_independent_stores(tmp_path, outcome):
    db_path = tmp_path / f"visibility-{outcome}.sqlite3"
    writer = SQLiteMemoryStore(db_path)
    observer = SQLiteMemoryStore(db_path)
    try:
        observer._conn.execute("PRAGMA query_only = ON")
        writer.record_session(
            OWNER_ALPHA, THREAD, RUN_BASELINE, "baseline summary", T0, T0, 1,
            [_control_fact()],
        )
        baseline = _raw_owner_snapshot(observer._conn, OWNER_ALPHA)

        events = EventLog()
        paused = threading.Event()
        release = threading.Event()
        calls = {"count": 0}
        original_add_fact = writer._add_fact_locked

        def paused_add_fact(*args, **kwargs):
            calls["count"] += 1
            result = original_add_fact(*args, **kwargs)
            if calls["count"] == 1:
                events.add("first_fact_written")
                paused.set()
                assert release.wait(WAIT_SECONDS), "release event timed out"
                events.add("writer_released")
                if outcome == "rollback":
                    raise InjectedFault("injected rollback after first fact")
            return result

        writer._add_fact_locked = paused_add_fact
        worker = Worker(lambda: writer.record_session(
            OWNER_ALPHA, THREAD, RUN_PENDING, "pending summary", T0, T0, 1,
            [_target_fact(), _second_fact()],
        )).start()
        try:
            assert paused.wait(WAIT_SECONDS), "writer did not reach the pause point"
            assert _raw_owner_snapshot(observer._conn, OWNER_ALPHA) == baseline
            assert events.snapshot() == ["first_fact_written"]
            release.set()
        finally:
            release.set()
            worker.join()

        if outcome == "commit":
            assert worker.error is None, worker.error_traceback
            assert worker.result is not None
            committed = _raw_owner_snapshot(observer._conn, OWNER_ALPHA)
            assert committed != baseline
            assert len(committed["episodic"]) == 2
            assert len(committed["semantic"]) == 3
            assert {
                row[2] for row in committed["episodic"]
            } == {RUN_BASELINE, RUN_PENDING}
            assert {
                row[1] for row in committed["semantic"]
            } == {CONTROL_KEY, TARGET_KEY, SECOND_KEY}
            assert _reopened_snapshot(db_path, OWNER_ALPHA) == committed
        else:
            assert isinstance(worker.error, InjectedFault), worker.error_traceback
            assert worker.result is None
            after_rollback = _raw_owner_snapshot(observer._conn, OWNER_ALPHA)
            assert after_rollback == baseline
            assert _reopened_snapshot(db_path, OWNER_ALPHA) == baseline
        assert events.snapshot() == ["first_fact_written", "writer_released"]
    finally:
        writer.close()
        observer.close()


@pytest.mark.parametrize("first", ["delete", "replay"])
def test_delete_and_old_source_replay_serialize_across_connections(tmp_path, first):
    db_path = tmp_path / f"contention-{first}.sqlite3"
    seed = _seed_shared_source(db_path)
    delete_store = SQLiteMemoryStore(db_path)
    replay_store = SQLiteMemoryStore(db_path)
    workers: list[Worker] = []
    release = threading.Event()
    try:
        events = EventLog()
        if first == "delete":
            delete_ready = threading.Event()
            marker_calls = {"count": 0}
            original_mark = delete_store._mark_deleted_digest_locked

            def pausing_mark(*args, **kwargs):
                marker_calls["count"] += 1
                result = original_mark(*args, **kwargs)
                if marker_calls["count"] == 2:
                    events.add("delete_markers_written")
                    delete_ready.set()
                    assert release.wait(WAIT_SECONDS), "release event timed out"
                    events.add("delete_released")
                return result

            delete_store._mark_deleted_digest_locked = pausing_mark
            original_begin = replay_store._begin_immediate

            def replay_begin() -> None:
                original_begin()
                events.add("replay_entered")

            replay_store._begin_immediate = replay_begin
            delete_worker = Worker(
                lambda: delete_store.delete(OWNER_ALPHA, seed["target_id"])
            ).start()
            workers.append(delete_worker)
            assert delete_ready.wait(WAIT_SECONDS), "delete did not reach the pause point"
            with _trace_begin_immediate(
                replay_store._conn, events, "replay_begin_reached_sqlite",
            ) as probe:
                replay_worker = Worker(lambda: replay_store.record_session(
                    OWNER_ALPHA, THREAD, RUN_B, "summary B", T0, T0, 1, [_target_fact()],
                )).start()
                workers.append(replay_worker)
                _assert_second_begin_reached_while_first_holds(
                    delete_store, replay_store, probe.reached, replay_worker, "delete-first",
                )
                release.set()
                _join_workers(workers)

            assert delete_worker.error is None, delete_worker.error_traceback
            assert delete_worker.result is True
            assert isinstance(replay_worker.error, MemorySourceDeletedError), (
                replay_worker.error_traceback
            )
            assert replay_worker.result is None
            names = events.snapshot()
            assert names.index("delete_markers_written") < names.index(
                "replay_begin_reached_sqlite"
            )
            assert names.index("replay_begin_reached_sqlite") < names.index("delete_released")
            assert names.index("delete_released") < names.index("replay_entered")
        else:
            replay_ready = threading.Event()
            original_add_fact = replay_store._add_fact_locked

            def pausing_add_fact(*args, **kwargs):
                result = original_add_fact(*args, **kwargs)
                events.add("replay_fact_done")
                replay_ready.set()
                assert release.wait(WAIT_SECONDS), "release event timed out"
                events.add("replay_released")
                return result

            replay_store._add_fact_locked = pausing_add_fact
            original_begin = delete_store._begin_immediate

            def delete_begin() -> None:
                original_begin()
                events.add("delete_entered")

            delete_store._begin_immediate = delete_begin
            replay_worker = Worker(lambda: replay_store.record_session(
                OWNER_ALPHA, THREAD, RUN_B, "summary B", T0, T0, 1, [_target_fact()],
            )).start()
            workers.append(replay_worker)
            assert replay_ready.wait(WAIT_SECONDS), "replay did not reach the pause point"
            with _trace_begin_immediate(
                delete_store._conn, events, "delete_begin_reached_sqlite",
            ) as probe:
                delete_worker = Worker(
                    lambda: delete_store.delete(OWNER_ALPHA, seed["target_id"])
                ).start()
                workers.append(delete_worker)
                _assert_second_begin_reached_while_first_holds(
                    replay_store, delete_store, probe.reached, delete_worker, "replay-first",
                )
                release.set()
                _join_workers(workers)

            assert replay_worker.error is None, replay_worker.error_traceback
            _, replay_semantic = replay_worker.result
            assert replay_semantic[0][0].memory_id == seed["target_id"]
            assert delete_worker.error is None, delete_worker.error_traceback
            assert delete_worker.result is True
            names = events.snapshot()
            assert names.index("replay_fact_done") < names.index(
                "delete_begin_reached_sqlite"
            )
            assert names.index("delete_begin_reached_sqlite") < names.index("replay_released")
            assert names.index("replay_released") < names.index("delete_entered")

        _assert_deleted_state(delete_store._conn, seed)
        reopened = SQLiteMemoryStore(db_path)
        try:
            _assert_deleted_state(reopened._conn, seed)
            assert reopened.is_source_deleted(OWNER_ALPHA, THREAD, RUN_A) is True
            assert reopened.is_source_deleted(OWNER_ALPHA, THREAD, RUN_B) is True
        finally:
            reopened.close()
        _assert_api_replay_conflict(db_path)
    finally:
        release.set()
        for worker in workers:
            if worker.finished.is_set() is False:
                worker.join()
        delete_store.close()
        replay_store.close()


def test_delete_rollback_releases_waiting_old_source_replay(tmp_path):
    db_path = tmp_path / "rollback-waiting.sqlite3"
    seed = _seed_shared_source(db_path)
    trigger_connection = sqlite3.connect(db_path)
    try:
        with trigger_connection:
            trigger_connection.execute(
                "CREATE TRIGGER fail_second_marker BEFORE INSERT ON deleted_memory_sources "
                "WHEN (SELECT COUNT(*) FROM deleted_memory_sources) >= 1 "
                "BEGIN SELECT RAISE(ABORT, 'second marker blocked'); END"
            )
    finally:
        trigger_connection.close()

    delete_store = SQLiteMemoryStore(db_path)
    replay_store = SQLiteMemoryStore(db_path)
    workers: list[Worker] = []
    release = threading.Event()
    try:
        events = EventLog()
        delete_ready = threading.Event()
        marker_calls = {"count": 0}
        original_mark = delete_store._mark_deleted_digest_locked

        def pausing_mark(*args, **kwargs):
            marker_calls["count"] += 1
            if marker_calls["count"] == 2:
                events.add("delete_ready_to_fail")
                delete_ready.set()
                assert release.wait(WAIT_SECONDS), "release event timed out"
                events.add("delete_released")
            return original_mark(*args, **kwargs)

        delete_store._mark_deleted_digest_locked = pausing_mark
        original_begin = replay_store._begin_immediate

        def replay_begin() -> None:
            original_begin()
            events.add("replay_entered")

        replay_store._begin_immediate = replay_begin
        delete_worker = Worker(
            lambda: delete_store.delete(OWNER_ALPHA, seed["target_id"])
        ).start()
        workers.append(delete_worker)
        assert delete_ready.wait(WAIT_SECONDS), "delete did not reach the pause point"
        with _trace_begin_immediate(
            replay_store._conn, events, "replay_begin_reached_sqlite",
        ) as probe:
            replay_worker = Worker(lambda: replay_store.record_session(
                OWNER_ALPHA, THREAD, RUN_B, "summary B", T0, T0, 1, [_target_fact()],
            )).start()
            workers.append(replay_worker)
            _assert_second_begin_reached_while_first_holds(
                delete_store, replay_store, probe.reached, replay_worker, "delete-rollback",
            )
            release.set()
            _join_workers(workers)

        assert isinstance(delete_worker.error, sqlite3.IntegrityError), (
            delete_worker.error_traceback
        )
        assert delete_worker.result is None
        assert replay_worker.error is None, replay_worker.error_traceback
        _, replay_semantic = replay_worker.result
        assert replay_semantic[0][0].memory_id == seed["target_id"]
        names = events.snapshot()
        assert names.index("delete_ready_to_fail") < names.index(
            "replay_begin_reached_sqlite"
        )
        assert names.index("replay_begin_reached_sqlite") < names.index("delete_released")
        assert names.index("delete_released") < names.index("replay_entered")

        _assert_rollback_state(delete_store._conn, seed)
        assert delete_store.is_source_deleted(OWNER_ALPHA, THREAD, RUN_A) is False
        assert delete_store.is_source_deleted(OWNER_ALPHA, THREAD, RUN_B) is False
        reopened = SQLiteMemoryStore(db_path)
        try:
            _assert_rollback_state(reopened._conn, seed)
        finally:
            reopened.close()
    finally:
        release.set()
        for worker in workers:
            if worker.finished.is_set() is False:
                worker.join()
        delete_store.close()
        replay_store.close()
