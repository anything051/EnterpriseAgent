"""Fault-injected memory write recovery checks on temporary synthetic SQLite files."""

from datetime import datetime, timezone
from uuid import uuid4

import pytest

from enterprise_rag.apps.enterprise_agent.contracts import AgentReport, TaskInput
from enterprise_rag.apps.enterprise_agent.memory import MemoryService, SQLiteMemoryStore

OWNER_A = "synthetic-recovery-owner-alpha"
OWNER_B = "synthetic-recovery-owner-beta"
THREAD = "thread-recovery"
RUN = "run-recovery"
T0 = datetime(2026, 6, 1, 9, tzinfo=timezone.utc)
QUESTION_A = "我叫 Alice。请记住：以后回答风格是简洁。"
QUESTION_B = "我叫 Bob。请记住：以后回答风格是详细。"
EXPECTED_KEYS_A = {"identity:name", "preference:response_style"}


class InjectedFault(RuntimeError):
    """Controlled failure injected before a semantic fact write."""


def _fail_add_fact_on(store: SQLiteMemoryStore, fail_on_call: int) -> list[int]:
    original = store.add_fact
    calls: list[int] = []

    def wrapper(*args, **kwargs):
        calls.append(len(calls) + 1)
        if len(calls) == fail_on_call:
            raise InjectedFault(f"injected before semantic fact #{fail_on_call}")
        return original(*args, **kwargs)

    store.add_fact = wrapper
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


def test_fault_before_first_fact_propagates_and_leaves_episodic_only(tmp_path):
    db_path = tmp_path / "recovery-first.sqlite3"
    store, service = _open_memory(db_path)
    try:
        calls = _fail_add_fact_on(store, 1)
        with pytest.raises(InjectedFault, match="semantic fact #1"):
            service.record_session(
                OWNER_A, THREAD, RUN, [{"role": "user", "content": QUESTION_A}], occurred_at=T0,
            )
        assert len(calls) == 1
    finally:
        store.close()

    store, service = _open_memory(db_path)
    try:
        state = _snapshot(store, OWNER_A)
        assert len(state["episodic"]) == 1
        assert "Alice" in state["episodic"][0].content
        assert state["semantic"] == []
        assert store.has_episodic(OWNER_A, THREAD, RUN) is True
    finally:
        store.close()


def test_fault_before_second_fact_propagates_and_leaves_first_fact_only(tmp_path):
    db_path = tmp_path / "recovery-second.sqlite3"
    store, service = _open_memory(db_path)
    try:
        calls = _fail_add_fact_on(store, 2)
        with pytest.raises(InjectedFault, match="semantic fact #2"):
            service.record_session(
                OWNER_A, THREAD, RUN, [{"role": "user", "content": QUESTION_A}], occurred_at=T0,
            )
        assert len(calls) == 2
    finally:
        store.close()

    store, service = _open_memory(db_path)
    try:
        state = _snapshot(store, OWNER_A)
        assert len(state["episodic"]) == 1
        assert len(state["semantic"]) == 1
        assert state["inactive"] == []
        residue = state["semantic"][0]
        assert residue.fact_key == "identity:name"
        assert residue.content == "Alice"
        assert residue.active is True
        assert residue.source_session == f"{THREAD}/{RUN}"
        assert residue.source.startswith(f"thread:{THREAD}/run:{RUN}/semantic:")
        assert {item.fact_key for item in state["semantic"]} == {"identity:name"}
    finally:
        store.close()


def test_direct_record_session_retry_twice_repairs_and_dedups(tmp_path):
    db_path = tmp_path / "recovery-retry.sqlite3"
    store, service = _open_memory(db_path)
    try:
        _fail_add_fact_on(store, 2)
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
    finally:
        store.close()


def test_direct_record_session_retry_after_first_fact_fault_repairs_all(tmp_path):
    db_path = tmp_path / "recovery-retry-first.sqlite3"
    store, service = _open_memory(db_path)
    try:
        _fail_add_fact_on(store, 1)
        with pytest.raises(InjectedFault):
            service.record_session(
                OWNER_A, THREAD, RUN, [{"role": "user", "content": QUESTION_A}], occurred_at=T0,
            )
    finally:
        store.close()

    store, service = _open_memory(db_path)
    try:
        messages = [{"role": "user", "content": QUESTION_A}]
        service.record_session(OWNER_A, THREAD, RUN, messages, occurred_at=T0)
        service.record_session(OWNER_A, THREAD, RUN, messages, occurred_at=T0)
        state = _snapshot(store, OWNER_A)
        assert len(state["episodic"]) == 1
        assert len(state["semantic"]) == 2
        assert state["inactive"] == []
        assert {item.fact_key for item in state["semantic"]} == EXPECTED_KEYS_A
    finally:
        store.close()


def test_owner_isolation_after_partial_write_same_thread_and_run(tmp_path):
    db_path = tmp_path / "recovery-isolation.sqlite3"
    store, service = _open_memory(db_path)
    try:
        _fail_add_fact_on(store, 2)
        with pytest.raises(InjectedFault):
            service.record_session(
                OWNER_A, THREAD, RUN, [{"role": "user", "content": QUESTION_A}], occurred_at=T0,
            )
    finally:
        store.close()

    store, service = _open_memory(db_path)
    try:
        assert store.has_episodic(OWNER_A, THREAD, RUN) is True
        assert store.has_episodic(OWNER_B, THREAD, RUN) is False

        service.record_session(
            OWNER_B, THREAD, RUN, [{"role": "user", "content": QUESTION_B}], occurred_at=T0,
        )

        alpha = _snapshot(store, OWNER_A)
        beta = _snapshot(store, OWNER_B)
        assert len(alpha["episodic"]) == 1
        assert len(beta["episodic"]) == 1
        assert alpha["episodic"][0].memory_id != beta["episodic"][0].memory_id

        assert {item.fact_key for item in alpha["semantic"]} == {"identity:name"}
        assert alpha["semantic"][0].content == "Alice"
        assert {item.fact_key for item in beta["semantic"]} == EXPECTED_KEYS_A
        by_key = {item.fact_key: item for item in beta["semantic"]}
        assert by_key["identity:name"].content == "Bob"
        assert by_key["preference:response_style"].content == "以后回答风格是详细"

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


def test_record_memory_writes_once_and_skips_repeat_without_residue(tmp_path):
    db_path = tmp_path / "recovery-hook-baseline.sqlite3"
    store, memory_service = _open_memory(db_path)
    try:
        service = _session_service(memory_service)
        task, report = TaskInput(kind="sales", question=QUESTION_A), _report()
        service._record_memory(OWNER_A, THREAD, RUN, task, report)
        service._record_memory(OWNER_A, THREAD, RUN, task, report)
        state = _snapshot(store, OWNER_A)
        assert len(state["episodic"]) == 1
        assert len(state["semantic"]) == 2
        assert state["inactive"] == []
        assert {item.fact_key for item in state["semantic"]} == EXPECTED_KEYS_A
    finally:
        store.close()


def test_record_memory_skips_fact_repair_when_episodic_residue_exists(tmp_path):
    db_path = tmp_path / "recovery-hook-defect.sqlite3"
    store, memory_service = _open_memory(db_path)
    try:
        service = _session_service(memory_service)
        task, report = TaskInput(kind="sales", question=QUESTION_A), _report()
        _fail_add_fact_on(store, 2)
        with pytest.raises(InjectedFault):
            service._record_memory(OWNER_A, THREAD, RUN, task, report)
    finally:
        store.close()

    store, memory_service = _open_memory(db_path)
    try:
        service = _session_service(memory_service)
        task, report = TaskInput(kind="sales", question=QUESTION_A), _report()
        after_crash = _snapshot(store, OWNER_A)
        assert len(after_crash["episodic"]) == 1
        assert {item.fact_key for item in after_crash["semantic"]} == {"identity:name"}

        service._record_memory(OWNER_A, THREAD, RUN, task, report)
        service._record_memory(OWNER_A, THREAD, RUN, task, report)
        after_retry = _snapshot(store, OWNER_A)
        assert len(after_retry["episodic"]) == 1
        assert {item.fact_key for item in after_retry["semantic"]} == {"identity:name"}
        assert after_retry["inactive"] == []

        service.memory_service.record_session(
            OWNER_A, THREAD, RUN, [{"role": "user", "content": QUESTION_A}], occurred_at=T0,
        )
        repaired = _snapshot(store, OWNER_A)
        assert len(repaired["episodic"]) == 1
        assert {item.fact_key for item in repaired["semantic"]} == EXPECTED_KEYS_A
        assert repaired["inactive"] == []
    finally:
        store.close()


def test_record_memory_skips_all_facts_when_fault_hit_first_fact(tmp_path):
    db_path = tmp_path / "recovery-hook-first.sqlite3"
    store, memory_service = _open_memory(db_path)
    try:
        service = _session_service(memory_service)
        task, report = TaskInput(kind="sales", question=QUESTION_A), _report()
        _fail_add_fact_on(store, 1)
        with pytest.raises(InjectedFault):
            service._record_memory(OWNER_A, THREAD, RUN, task, report)
    finally:
        store.close()

    store, memory_service = _open_memory(db_path)
    try:
        service = _session_service(memory_service)
        task, report = TaskInput(kind="sales", question=QUESTION_A), _report()
        assert len(_snapshot(store, OWNER_A)["episodic"]) == 1
        assert _snapshot(store, OWNER_A)["semantic"] == []

        service._record_memory(OWNER_A, THREAD, RUN, task, report)
        service._record_memory(OWNER_A, THREAD, RUN, task, report)
        after_retry = _snapshot(store, OWNER_A)
        assert len(after_retry["episodic"]) == 1
        assert after_retry["semantic"] == []
    finally:
        store.close()
