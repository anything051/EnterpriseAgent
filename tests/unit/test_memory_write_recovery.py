"""Fault-injected memory write atomicity checks on temporary synthetic SQLite files."""

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from enterprise_rag.apps.enterprise_agent.contracts import AgentReport, TaskInput
from enterprise_rag.apps.enterprise_agent.memory import (
    FactCandidate, MemoryService, SQLiteMemoryStore,
)

OWNER_A = "synthetic-recovery-owner-alpha"
OWNER_B = "synthetic-recovery-owner-beta"
THREAD = "thread-recovery"
RUN = "run-recovery"
T0 = datetime(2026, 6, 1, 9, tzinfo=timezone.utc)
T_OLD = T0 - timedelta(hours=2)
T_MID = T0 - timedelta(hours=1)
VALID_UNTIL = T0 + timedelta(days=1)
QUESTION_A = "我叫 Alice。请记住：以后回答风格是简洁。"
QUESTION_B = "我叫 Bob。请记住：以后回答风格是详细。"
NO_FACT_QUESTION = "今天天气不错。"
EXPECTED_KEYS_A = {"identity:name", "preference:response_style"}


class InjectedFault(RuntimeError):
    """Controlled failure injected before a semantic fact write."""


def _fail_fact_on(store: SQLiteMemoryStore, fail_on_call: int) -> list[int]:
    """Wrap the fact-write seam, preferring the transaction-local helper when present."""

    calls: list[int] = []

    def wrap(original):
        def wrapper(*args, **kwargs):
            calls.append(len(calls) + 1)
            if len(calls) == fail_on_call:
                raise InjectedFault(f"injected before semantic fact #{fail_on_call}")
            return original(*args, **kwargs)

        return wrapper

    for name in ("_add_fact_locked", "add_fact"):
        if hasattr(store, name):
            setattr(store, name, wrap(getattr(store, name)))
            break
    return calls


def _open_memory(path):
    store = SQLiteMemoryStore(path)
    return store, MemoryService(store)


def _report() -> AgentReport:
    return AgentReport(
        task_id=uuid4(), status="completed", stop_reason="done", sections=[], evidence=[],
        missing_tools=[], audit=[], model_calls=0, dropped_calls=0, elapsed_ms=0.0,
        input_tokens=None, output_tokens=None,
    )


def _session_service(memory_service: MemoryService):
    pytest.importorskip("langgraph.graph")
    from enterprise_rag.apps.enterprise_agent.agents.sessions import SessionService

    service = object.__new__(SessionService)
    service.memory_service = memory_service
    return service


def _snapshot(store: SQLiteMemoryStore, owner: str) -> dict:
    episodic = store.list_episodic(owner)
    semantic = store.list_semantic(owner, include_inactive=True, now=T0)
    return {
        "episodic": episodic,
        "semantic": semantic,
        "active": [item for item in semantic if item.active],
        "inactive": [item for item in semantic if not item.active],
    }


def _raw_semantic(store: SQLiteMemoryStore, owner: str) -> list[dict]:
    rows = store._conn.execute(
        "SELECT memory_id,fact_key,content,active,supersedes,superseded_by,invalidation_reason,"
        "invalidated_at,valid_until,occurred_at,created_at FROM semantic_memories "
        "WHERE owner_id=? ORDER BY memory_id",
        (owner,),
    ).fetchall()
    return [dict(row) for row in rows]


def _seed_conflict_chain(store: SQLiteMemoryStore, *, valid_until=VALID_UNTIL):
    old, _ = store.add_fact(
        OWNER_A,
        FactCandidate(kind="fact", fact_key="identity:name", content="OldAlice", confidence=0.9),
        "thread-seed", "run-seed-old", T_OLD, T_OLD,
    )
    mid, superseded = store.add_fact(
        OWNER_A,
        FactCandidate(
            kind="fact", fact_key="identity:name", content="MidAlice", confidence=0.9,
            valid_until=valid_until,
        ),
        "thread-seed", "run-seed-mid", T_MID, T_MID,
    )
    assert superseded is not None and superseded.memory_id == old.memory_id
    return old, mid


@pytest.mark.parametrize("fail_on_call", [1, 2])
def test_fault_during_fact_write_leaves_no_residue_same_connection_and_after_reopen(tmp_path, fail_on_call):
    db_path = tmp_path / f"recovery-fault-{fail_on_call}.sqlite3"
    store, service = _open_memory(db_path)
    try:
        calls = _fail_fact_on(store, fail_on_call)
        with pytest.raises(InjectedFault, match=f"semantic fact #{fail_on_call}"):
            service.record_session(
                OWNER_A, THREAD, RUN, [{"role": "user", "content": QUESTION_A}], occurred_at=T0,
            )
        assert len(calls) == fail_on_call
        same = _snapshot(store, OWNER_A)
        assert same["episodic"] == []
        assert same["semantic"] == []
        assert store.has_episodic(OWNER_A, THREAD, RUN) is False
    finally:
        store.close()

    store, service = _open_memory(db_path)
    try:
        reopened = _snapshot(store, OWNER_A)
        assert reopened["episodic"] == []
        assert reopened["semantic"] == []
        assert store.has_episodic(OWNER_A, THREAD, RUN) is False
    finally:
        store.close()


@pytest.mark.parametrize("fail_on_call", [1, 2])
def test_fault_after_superseding_existing_fact_restores_value_validity_and_history(tmp_path, fail_on_call):
    db_path = tmp_path / f"recovery-supersede-{fail_on_call}.sqlite3"
    store, service = _open_memory(db_path)
    try:
        old, mid = _seed_conflict_chain(store)
        before = _raw_semantic(store, OWNER_A)
        _fail_fact_on(store, fail_on_call)
        with pytest.raises(InjectedFault):
            service.record_session(
                OWNER_A, THREAD, RUN, [{"role": "user", "content": QUESTION_A}], occurred_at=T0,
            )
        assert _raw_semantic(store, OWNER_A) == before
        assert _snapshot(store, OWNER_A)["episodic"] == []
    finally:
        store.close()

    store, service = _open_memory(db_path)
    try:
        assert _raw_semantic(store, OWNER_A) == before
        assert _snapshot(store, OWNER_A)["episodic"] == []
        active = store.list_semantic(OWNER_A, now=T0)
        assert [item.memory_id for item in active] == [mid.memory_id]
        assert active[0].content == "MidAlice"
        assert active[0].valid_until == VALID_UNTIL
        assert active[0].supersedes == old.memory_id
        assert active[0].superseded_by is None
        history = store.get(OWNER_A, old.memory_id)
        assert history.active is False
        assert history.superseded_by == mid.memory_id
        assert history.invalidation_reason == "superseded"
    finally:
        store.close()


@pytest.mark.parametrize("fail_on_call", [1, 2])
def test_direct_record_session_retry_twice_after_fault_completes_with_stable_ids(tmp_path, fail_on_call):
    db_path = tmp_path / f"recovery-direct-retry-{fail_on_call}.sqlite3"
    store, service = _open_memory(db_path)
    try:
        _fail_fact_on(store, fail_on_call)
        with pytest.raises(InjectedFault):
            service.record_session(
                OWNER_A, THREAD, RUN, [{"role": "user", "content": QUESTION_A}], occurred_at=T0,
            )
    finally:
        store.close()

    store, service = _open_memory(db_path)
    try:
        messages = [{"role": "user", "content": QUESTION_A}]
        first = service.record_session(OWNER_A, THREAD, RUN, messages, occurred_at=T0)
        second = service.record_session(OWNER_A, THREAD, RUN, messages, occurred_at=T0)
        assert first.episodic.memory_id == second.episodic.memory_id
        assert [item.memory_id for item in first.semantic] == [item.memory_id for item in second.semantic]
        assert second.superseded == []

        state = _snapshot(store, OWNER_A)
        assert len(state["episodic"]) == 1
        assert len(state["semantic"]) == 2
        assert len(state["active"]) == 2
        assert state["inactive"] == []
        assert {item.fact_key for item in state["semantic"]} == EXPECTED_KEYS_A
        by_key = {item.fact_key: item for item in state["semantic"]}
        assert by_key["identity:name"].content == "Alice"
        assert by_key["preference:response_style"].content == "以后回答风格是简洁"
        for item in state["semantic"]:
            assert item.active is True
            assert item.source_session == f"{THREAD}/{RUN}"
            assert item.source.startswith(f"thread:{THREAD}/run:{RUN}/semantic:")
            assert item.occurred_at == T0
            assert item.supersedes is None
            assert item.superseded_by is None
            assert item.invalidation_reason is None
        assert state["episodic"][0].occurred_at == T0
        assert state["episodic"][0].source.startswith(f"thread:{THREAD}/run:{RUN}/episodic:")
    finally:
        store.close()


def test_direct_record_session_retry_twice_keeps_single_conflict_chain(tmp_path):
    db_path = tmp_path / "recovery-direct-conflict.sqlite3"
    store, service = _open_memory(db_path)
    try:
        old, mid = _seed_conflict_chain(store)
        _fail_fact_on(store, 2)
        with pytest.raises(InjectedFault):
            service.record_session(
                OWNER_A, THREAD, RUN, [{"role": "user", "content": QUESTION_A}], occurred_at=T0,
            )
    finally:
        store.close()

    store, service = _open_memory(db_path)
    try:
        messages = [{"role": "user", "content": QUESTION_A}]
        first = service.record_session(OWNER_A, THREAD, RUN, messages, occurred_at=T0)
        second = service.record_session(OWNER_A, THREAD, RUN, messages, occurred_at=T0)
        assert first.episodic.memory_id == second.episodic.memory_id
        assert [item.memory_id for item in first.semantic] == [item.memory_id for item in second.semantic]
        assert second.superseded == []

        all_facts = store.list_semantic(OWNER_A, include_inactive=True, now=T0)
        assert len(all_facts) == 4
        active = [item for item in all_facts if item.active]
        assert len(active) == 2
        by_key = {item.fact_key: item for item in active}
        new_name = by_key["identity:name"]
        assert new_name.content == "Alice"
        assert new_name.supersedes == mid.memory_id
        assert new_name.superseded_by is None
        assert by_key["preference:response_style"].content == "以后回答风格是简洁"

        mid_after = store.get(OWNER_A, mid.memory_id)
        assert mid_after.active is False
        assert mid_after.superseded_by == new_name.memory_id
        assert mid_after.invalidation_reason == "superseded"
        assert mid_after.valid_until == VALID_UNTIL
        old_after = store.get(OWNER_A, old.memory_id)
        assert old_after.active is False
        assert old_after.superseded_by == mid.memory_id
        assert old_after.invalidation_reason == "superseded"
    finally:
        store.close()


@pytest.mark.parametrize("fail_on_call", [1, 2])
def test_record_memory_hook_retry_twice_after_fault_uses_actual_event_time(tmp_path, fail_on_call):
    db_path = tmp_path / f"recovery-hook-retry-{fail_on_call}.sqlite3"
    store, memory_service = _open_memory(db_path)
    try:
        service = _session_service(memory_service)
        task, report = TaskInput(kind="sales", question=QUESTION_A), _report()
        _fail_fact_on(store, fail_on_call)
        with pytest.raises(InjectedFault):
            service._record_memory(OWNER_A, THREAD, RUN, task, report)
        same = _snapshot(store, OWNER_A)
        assert same["episodic"] == []
        assert same["semantic"] == []
    finally:
        store.close()

    store, memory_service = _open_memory(db_path)
    try:
        service = _session_service(memory_service)
        task, report = TaskInput(kind="sales", question=QUESTION_A), _report()
        assert _snapshot(store, OWNER_A)["episodic"] == []
        assert _snapshot(store, OWNER_A)["semantic"] == []

        before = datetime.now(timezone.utc)
        service._record_memory(OWNER_A, THREAD, RUN, task, report)
        first = _snapshot(store, OWNER_A)
        service._record_memory(OWNER_A, THREAD, RUN, task, report)
        second = _snapshot(store, OWNER_A)
        after = datetime.now(timezone.utc)

        assert [item.memory_id for item in first["episodic"]] == [item.memory_id for item in second["episodic"]]
        assert [item.memory_id for item in first["semantic"]] == [item.memory_id for item in second["semantic"]]
        assert len(second["episodic"]) == 1
        assert len(second["semantic"]) == 2
        assert len(second["active"]) == 2
        assert second["inactive"] == []
        assert {item.fact_key for item in second["semantic"]} == EXPECTED_KEYS_A
        episodic = second["episodic"][0]
        assert before <= episodic.occurred_at <= after
        for item in second["semantic"]:
            assert item.source_session == f"{THREAD}/{RUN}"
            assert item.source.startswith(f"thread:{THREAD}/run:{RUN}/semantic:")
            assert item.occurred_at == episodic.occurred_at
            assert item.created_at == episodic.created_at
            assert item.supersedes is None
            assert item.superseded_by is None
            assert item.invalidation_reason is None
    finally:
        store.close()


def test_record_memory_hook_retry_twice_keeps_single_conflict_chain(tmp_path):
    db_path = tmp_path / "recovery-hook-conflict.sqlite3"
    store, memory_service = _open_memory(db_path)
    try:
        old, mid = _seed_conflict_chain(store, valid_until=None)
        service = _session_service(memory_service)
        task, report = TaskInput(kind="sales", question=QUESTION_A), _report()
        _fail_fact_on(store, 2)
        with pytest.raises(InjectedFault):
            service._record_memory(OWNER_A, THREAD, RUN, task, report)
    finally:
        store.close()

    store, memory_service = _open_memory(db_path)
    try:
        service = _session_service(memory_service)
        task, report = TaskInput(kind="sales", question=QUESTION_A), _report()
        assert store.get(OWNER_A, mid.memory_id).active is True
        service._record_memory(OWNER_A, THREAD, RUN, task, report)
        service._record_memory(OWNER_A, THREAD, RUN, task, report)
        all_facts = store.list_semantic(OWNER_A, include_inactive=True, now=datetime.now(timezone.utc))
        assert len(all_facts) == 4
        active = [item for item in all_facts if item.active]
        by_key = {item.fact_key: item for item in active}
        new_name = by_key["identity:name"]
        assert new_name.content == "Alice"
        assert new_name.supersedes == mid.memory_id
        assert store.get(OWNER_A, mid.memory_id).superseded_by == new_name.memory_id
        assert store.get(OWNER_A, mid.memory_id).active is False
        assert store.get(OWNER_A, old.memory_id).superseded_by == mid.memory_id
    finally:
        store.close()


def test_owner_isolation_after_failed_write_same_thread_and_run(tmp_path):
    db_path = tmp_path / "recovery-isolation.sqlite3"
    store, service = _open_memory(db_path)
    try:
        _fail_fact_on(store, 2)
        with pytest.raises(InjectedFault):
            service.record_session(
                OWNER_A, THREAD, RUN, [{"role": "user", "content": QUESTION_A}], occurred_at=T0,
            )
        assert _snapshot(store, OWNER_A)["episodic"] == []
        assert _snapshot(store, OWNER_A)["semantic"] == []
        assert store.has_episodic(OWNER_A, THREAD, RUN) is False
        assert store.has_episodic(OWNER_B, THREAD, RUN) is False
    finally:
        store.close()

    store, service = _open_memory(db_path)
    try:
        assert store.has_episodic(OWNER_A, THREAD, RUN) is False
        service.record_session(
            OWNER_B, THREAD, RUN, [{"role": "user", "content": QUESTION_B}], occurred_at=T0,
        )
        service.record_session(
            OWNER_A, THREAD, RUN, [{"role": "user", "content": QUESTION_A}], occurred_at=T0,
        )

        alpha = _snapshot(store, OWNER_A)
        beta = _snapshot(store, OWNER_B)
        assert len(alpha["episodic"]) == 1
        assert len(beta["episodic"]) == 1
        assert alpha["episodic"][0].memory_id != beta["episodic"][0].memory_id

        assert {item.fact_key for item in alpha["semantic"]} == EXPECTED_KEYS_A
        alpha_by_key = {item.fact_key: item for item in alpha["semantic"]}
        assert alpha_by_key["identity:name"].content == "Alice"
        assert alpha_by_key["preference:response_style"].content == "以后回答风格是简洁"
        assert {item.fact_key for item in beta["semantic"]} == EXPECTED_KEYS_A
        beta_by_key = {item.fact_key: item for item in beta["semantic"]}
        assert beta_by_key["identity:name"].content == "Bob"
        assert beta_by_key["preference:response_style"].content == "以后回答风格是详细"

        alpha_ids = {item.memory_id for item in alpha["episodic"] + alpha["semantic"]}
        beta_ids = {item.memory_id for item in beta["episodic"] + beta["semantic"]}
        assert alpha_ids.isdisjoint(beta_ids)
        assert all(item.active for item in alpha["semantic"] + beta["semantic"])
        assert alpha["inactive"] == [] and beta["inactive"] == []

        alpha_context = service.context(OWNER_A, "我叫什么？回答风格是什么？")
        beta_context = service.context(OWNER_B, "我叫什么？回答风格是什么？")
        assert {item.memory_id for item in alpha_context.items}.isdisjoint(beta_ids)
        assert {item.memory_id for item in beta_context.items}.isdisjoint(alpha_ids)
        assert any("Alice" in item.content for item in alpha_context.items)
        assert all("Bob" not in item.content for item in alpha_context.items)
        assert any("Bob" in item.content for item in beta_context.items)
        assert all("Alice" not in item.content for item in beta_context.items)
    finally:
        store.close()


def test_zero_fact_session_completes_normally_direct_and_hook(tmp_path):
    db_path = tmp_path / "recovery-zero-facts.sqlite3"
    store, memory_service = _open_memory(db_path)
    try:
        direct = memory_service.record_session(
            OWNER_A, "thread-zero-direct", "run-zero-direct",
            [{"role": "user", "content": NO_FACT_QUESTION}], occurred_at=T0,
        )
        assert direct.semantic == []
        assert direct.superseded == []
        assert "天气" in direct.episodic.content
    finally:
        store.close()

    store, memory_service = _open_memory(db_path)
    try:
        service = _session_service(memory_service)
        task, report = TaskInput(kind="sales", question=NO_FACT_QUESTION), _report()
        service._record_memory(OWNER_A, "thread-zero-hook", "run-zero-hook", task, report)
        service._record_memory(OWNER_A, "thread-zero-hook", "run-zero-hook", task, report)
        episodic = store.list_episodic(OWNER_A)
        assert len(episodic) == 2
        assert store.list_semantic(OWNER_A, include_inactive=True, now=T0) == []
        assert {item.run_id for item in episodic} == {"run-zero-direct", "run-zero-hook"}
    finally:
        store.close()


def test_legacy_partial_residue_is_not_auto_backfilled(tmp_path):
    db_path = tmp_path / "recovery-legacy-residue.sqlite3"
    store, memory_service = _open_memory(db_path)
    try:
        store.save_session(OWNER_A, THREAD, RUN, "legacy partial summary", T0, T0, 1)
        store.add_fact(
            OWNER_A,
            FactCandidate(kind="fact", fact_key="identity:name", content="Alice", confidence=0.95),
            THREAD, RUN, T0, T0,
        )
    finally:
        store.close()

    store, memory_service = _open_memory(db_path)
    try:
        service = _session_service(memory_service)
        task, report = TaskInput(kind="sales", question=QUESTION_A), _report()
        service._record_memory(OWNER_A, THREAD, RUN, task, report)
        service._record_memory(OWNER_A, THREAD, RUN, task, report)
        state = _snapshot(store, OWNER_A)
        assert len(state["episodic"]) == 1
        assert {item.fact_key for item in state["semantic"]} == {"identity:name"}
        assert state["inactive"] == []
    finally:
        store.close()


def test_deleting_one_fact_then_replaying_completed_run_does_not_resurrect(tmp_path):
    db_path = tmp_path / "recovery-delete-replay.sqlite3"
    store, memory_service = _open_memory(db_path)
    try:
        service = _session_service(memory_service)
        task, report = TaskInput(kind="sales", question=QUESTION_A), _report()
        service._record_memory(OWNER_A, THREAD, RUN, task, report)
        before = _snapshot(store, OWNER_A)
        assert len(before["episodic"]) == 1
        assert len(before["semantic"]) == 2
        victim = next(item for item in before["semantic"] if item.fact_key == "preference:response_style")
        survivor = next(item for item in before["semantic"] if item.fact_key == "identity:name")
        assert store.delete(OWNER_A, victim.memory_id) is True

        service._record_memory(OWNER_A, THREAD, RUN, task, report)
        service._record_memory(OWNER_A, THREAD, RUN, task, report)
        after = _snapshot(store, OWNER_A)
        assert len(after["episodic"]) == 1
        assert [item.memory_id for item in after["semantic"]] == [survivor.memory_id]
        assert store.get(OWNER_A, victim.memory_id) is None
    finally:
        store.close()


class _FakeSessionStore:
    """Synthetic SessionStore double: no Postgres, only the completed-report resume branch."""

    def __init__(self, row: dict):
        self.row = row
        self.prepare_calls = 0
        self.lock_run_calls = 0
        self.save_report_calls = 0

    @contextmanager
    def lock_run(self, owner, role, thread):
        self.lock_run_calls += 1
        yield object()

    def prepare(self, conn, thread, run, task, retry=True):
        self.prepare_calls += 1
        return dict(self.row)

    def save_report(self, conn, thread, run, report):
        self.save_report_calls += 1
        raise AssertionError("completed report must not be regenerated")

    def checkpointer(self, conn):
        raise AssertionError("completed report must not rebuild the graph")


def test_resume_existing_report_branch_fills_memory_without_regenerating_report(tmp_path):
    pytest.importorskip("langgraph.graph")
    from enterprise_rag.apps.enterprise_agent.agents.sessions import SessionService

    db_path = tmp_path / "recovery-resume-report.sqlite3"
    thread, run = uuid4(), uuid4()
    report = _report().model_copy(update={"task_id": run})
    task = TaskInput(kind="sales", question=QUESTION_A)
    row = {
        "run_id": run,
        "task": task.model_dump(mode="json"),
        "started_at": T0,
        "report": report.model_dump(mode="json"),
        "state_version": 1,
        "retry_enabled": True,
    }
    fake_store = _FakeSessionStore(row)

    store, memory_service = _open_memory(db_path)
    try:
        service = SessionService(fake_store, object(), object(), memory_service=memory_service)
        _fail_fact_on(store, 2)
        with pytest.raises(InjectedFault):
            service.resume(OWNER_A, "analyst", thread, run)
        assert _snapshot(store, OWNER_A)["episodic"] == []
        assert _snapshot(store, OWNER_A)["semantic"] == []
        assert fake_store.save_report_calls == 0
        assert fake_store.lock_run_calls == 1
    finally:
        store.close()

    store, memory_service = _open_memory(db_path)
    try:
        service = SessionService(fake_store, object(), object(), memory_service=memory_service)
        resumed = service.resume(OWNER_A, "analyst", thread, run)
        assert resumed.report == report
        assert resumed.run_id == run
        assert fake_store.save_report_calls == 0
        assert fake_store.lock_run_calls == 2
        assert fake_store.prepare_calls == 2

        state = _snapshot(store, OWNER_A)
        assert len(state["episodic"]) == 1
        assert len(state["semantic"]) == 2
        assert {item.fact_key for item in state["semantic"]} == EXPECTED_KEYS_A

        service.resume(OWNER_A, "analyst", thread, run)
        replay = _snapshot(store, OWNER_A)
        assert [item.memory_id for item in replay["episodic"]] == [item.memory_id for item in state["episodic"]]
        assert [item.memory_id for item in replay["semantic"]] == [item.memory_id for item in state["semantic"]]
        assert fake_store.save_report_calls == 0
    finally:
        store.close()
