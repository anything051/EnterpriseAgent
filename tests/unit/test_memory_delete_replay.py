"""EA-017: deleted-source replay protection on temporary synthetic SQLite files.

These tests pin the post-fix semantics for the EA-016/EA-016F replay defect: a
successful owner-scoped DELETE records a minimal (owner, thread, run) source marker in
the same transaction, and later writes to that marked source are blocked atomically.
Other owners, other runs, retained rows, and explicit new-run resupply stay unaffected.
"""

from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
import sqlite3
import sys
from types import ModuleType
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from enterprise_rag.apps.enterprise_agent.api import create_enterprise_app
from enterprise_rag.apps.enterprise_agent.contracts import AgentReport, ReportSection, TaskInput
from enterprise_rag.apps.enterprise_agent.memory import (
    FactCandidate, MemoryService, SQLiteMemoryStore,
)
from enterprise_rag.config import Settings


OWNER_A = "synthetic-delete-replay-owner-alpha"
OWNER_B = "synthetic-delete-replay-owner-beta"
LEGACY_OWNER = "synthetic-legacy-owner"
LEGACY_THREAD = "legacy-thread"
LEGACY_RUN = "legacy-run"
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

# Fixed synthetic task_id is constructed at runtime so no UUID or long-hex literal enters source.
TASK_ID = UUID(int=int("17" * 16, 16))
TASK_THREAD = f"task:{TASK_ID}"
TASK_RUN = str(TASK_ID)
TASK_SECTION_TEXT = "已生成合成销售报告。"
TASK_SECTION = ReportSection(
    title="合成报告", text=TASK_SECTION_TEXT, evidence_id="synthetic-job-evidence-0001",
)
TASK_SUMMARY = f"2条消息；用户：{QUESTION_A}；助手：{TASK_SECTION_TEXT}"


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


def _api_owner(role: str, token: str) -> str:
    return sha256(b"enterprise-thread-v1\0" + role.encode() + b"\0" + token.encode()).hexdigest()


def _marker_rows(db_path) -> list[dict]:
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        return [
            dict(row)
            for row in conn.execute(
                "SELECT source_digest, deleted_at FROM deleted_memory_sources ORDER BY source_digest"
            ).fetchall()
        ]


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


def _post_session_response(
    client: TestClient, token: str, *, run_id: str = RUN, content: str = QUESTION_A,
):
    return client.post(
        "/agent/memories/sessions",
        headers=_headers(token),
        json={
            "thread_id": THREAD,
            "run_id": run_id,
            "occurred_at": T0.isoformat(),
            "messages": [{"role": "user", "content": content}],
        },
    )


def _post_session(client: TestClient, token: str, *, run_id: str = RUN, content: str = QUESTION_A) -> dict:
    response = _post_session_response(client, token, run_id=run_id, content=content)
    assert response.status_code == 201, response.text
    return response.json()


def _assert_deleted_conflict(response, forbidden=()) -> dict:
    assert response.status_code == 409, response.text
    payload = response.json()
    assert payload["error"]["code"] == "memory_source_deleted"
    assert "new run" in payload["error"]["message"].lower()
    for value in forbidden:
        assert value not in response.text
    return payload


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


def test_api_replay_after_deleting_fact_only_is_blocked_without_rebuild(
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

    marker_digest = SQLiteMemoryStore._source_digest(
        _api_owner("analyst", ANALYST_TOKEN), THREAD, RUN,
    )
    markers = _marker_rows(db_path)
    assert [row["source_digest"] for row in markers] == [marker_digest]
    assert len(marker_digest) == 64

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

        forbidden = (
            TARGET_CONTENT, CONTROL_CONTENT, SUMMARY_CONTENT, target_id, episodic_id,
            THREAD, RUN,
        )
        for _ in range(2):
            _assert_deleted_conflict(_post_session_response(client, ANALYST_TOKEN), forbidden=forbidden)

        assert _layer_state(client, ANALYST_TOKEN) == reopened
        assert _api_context_state(client, ANALYST_TOKEN, TARGET_QUERY) == {
            "episodic": (episodic_id, episodic_source, SUMMARY_CONTENT),
        }

        viewer_replay = _post_session(client, VIEWER_TOKEN, content=QUESTION_B)
        assert viewer_replay["episodic"]["memory_id"] == other_owner_before[0]["episodic"][0][0]
        assert (
            _layer_state(client, VIEWER_TOKEN),
            _api_context_state(client, VIEWER_TOKEN, TARGET_QUERY),
        ) == other_owner_before

    assert len(_marker_rows(db_path)) == 1


def test_api_replay_after_deleting_summary_and_fact_is_blocked_without_rebuild(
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

        forbidden = (
            TARGET_CONTENT, CONTROL_CONTENT, SUMMARY_CONTENT, target_id, episodic_id,
            THREAD, RUN,
        )
        for _ in range(2):
            _assert_deleted_conflict(_post_session_response(client, ANALYST_TOKEN), forbidden=forbidden)

        assert _layer_state(client, ANALYST_TOKEN) == reopened
        assert _api_context_state(client, ANALYST_TOKEN, TARGET_QUERY) == {}
        assert _api_context_state(client, ANALYST_TOKEN, "消息摘要") == {}
        assert _api_context_state(client, ANALYST_TOKEN, "Alice") == {
            "semantic": (control_id, control_source, CONTROL_CONTENT),
        }

        viewer_replay = _post_session(client, VIEWER_TOKEN, content=QUESTION_B)
        assert viewer_replay["episodic"]["memory_id"] == other_owner_before[0]["episodic"][0][0]
        assert (
            _layer_state(client, VIEWER_TOKEN),
            _api_context_state(client, VIEWER_TOKEN, TARGET_QUERY),
        ) == other_owner_before

    assert len(_marker_rows(db_path)) == 1


def test_api_replay_after_deleting_summary_only_is_blocked_without_rebuild(
    tmp_path, fixed_memory_clock,
):
    db_path = tmp_path / "api-delete-summary-only.sqlite3"
    with TestClient(_memory_app(db_path)) as client:
        created = _post_session(client, ANALYST_TOKEN)
        episodic_id = created["episodic"]["memory_id"]
        target_id = _by_key(created, TARGET_KEY)["memory_id"]
        control_id = _by_key(created, CONTROL_KEY)["memory_id"]
        target_source = f"thread:{THREAD}/run:{RUN}/semantic:{target_id}"
        control_source = f"thread:{THREAD}/run:{RUN}/semantic:{control_id}"
        _delete(client, ANALYST_TOKEN, episodic_id)

    with TestClient(_memory_app(db_path)) as client:
        reopened = _layer_state(client, ANALYST_TOKEN)
        assert reopened["episodic"] == ()
        assert {row[0] for row in reopened["semantic"]} == {target_id, control_id}
        assert _api_context_state(client, ANALYST_TOKEN, TARGET_QUERY) == {
            "semantic": (target_id, target_source, TARGET_CONTENT),
        }

        forbidden = (TARGET_CONTENT, CONTROL_CONTENT, SUMMARY_CONTENT, target_id, episodic_id)
        for _ in range(2):
            _assert_deleted_conflict(_post_session_response(client, ANALYST_TOKEN), forbidden=forbidden)

        assert _layer_state(client, ANALYST_TOKEN) == reopened
        assert _api_context_state(client, ANALYST_TOKEN, TARGET_QUERY) == {
            "semantic": (target_id, target_source, TARGET_CONTENT),
        }
        assert _api_context_state(client, ANALYST_TOKEN, "Alice") == {
            "semantic": (control_id, control_source, CONTROL_CONTENT),
        }

    assert len(_marker_rows(db_path)) == 1


def test_api_delete_markers_are_isolated_between_owners(tmp_path, fixed_memory_clock):
    db_path = tmp_path / "api-owner-isolation.sqlite3"
    with TestClient(_memory_app(db_path)) as client:
        analyst = _post_session(client, ANALYST_TOKEN)
        viewer = _post_session(client, VIEWER_TOKEN, content=QUESTION_B)
        analyst_episodic = analyst["episodic"]["memory_id"]
        analyst_target = _by_key(analyst, TARGET_KEY)["memory_id"]
        analyst_control = _by_key(analyst, CONTROL_KEY)["memory_id"]
        viewer_episodic = viewer["episodic"]["memory_id"]
        viewer_target = _by_key(viewer, TARGET_KEY)["memory_id"]
        viewer_control = _by_key(viewer, CONTROL_KEY)["memory_id"]
        _delete(client, ANALYST_TOKEN, analyst_target)

    with TestClient(_memory_app(db_path)) as client:
        _assert_deleted_conflict(
            _post_session_response(client, ANALYST_TOKEN),
            forbidden=(TARGET_CONTENT, CONTROL_CONTENT, SUMMARY_CONTENT, analyst_target, analyst_episodic),
        )
        viewer_replay = _post_session(client, VIEWER_TOKEN, content=QUESTION_B)
        assert viewer_replay["episodic"]["memory_id"] == viewer_episodic
        assert _by_key(viewer_replay, TARGET_KEY)["memory_id"] == viewer_target
        assert _by_key(viewer_replay, CONTROL_KEY)["memory_id"] == viewer_control

        _delete(client, VIEWER_TOKEN, viewer_target)
        _assert_deleted_conflict(
            _post_session_response(client, VIEWER_TOKEN, content=QUESTION_B),
            forbidden=("详细", "Bob", viewer_target, viewer_episodic),
        )

        analyst_state = _layer_state(client, ANALYST_TOKEN)
        assert analyst_state["episodic"][0][0] == analyst_episodic
        assert _semantic_row(analyst_state, CONTROL_KEY)[0] == analyst_control
        viewer_state = _layer_state(client, VIEWER_TOKEN)
        assert viewer_state["episodic"][0][0] == viewer_episodic
        assert _semantic_row(viewer_state, CONTROL_KEY)[0] == viewer_control

    markers = _marker_rows(db_path)
    assert {row["source_digest"] for row in markers} == {
        SQLiteMemoryStore._source_digest(_api_owner("analyst", ANALYST_TOKEN), THREAD, RUN),
        SQLiteMemoryStore._source_digest(_api_owner("viewer", VIEWER_TOKEN), THREAD, RUN),
    }


def test_api_normal_duplicate_session_without_deletion_stays_idempotent(
    tmp_path, fixed_memory_clock,
):
    db_path = tmp_path / "api-normal-idempotency.sqlite3"
    with TestClient(_memory_app(db_path)) as client:
        first = _post_session(client, ANALYST_TOKEN)
        second = _post_session(client, ANALYST_TOKEN)
        assert second == first
        assert len(_layer_state(client, ANALYST_TOKEN)["episodic"]) == 1
        assert len(_layer_state(client, ANALYST_TOKEN)["semantic"]) == 2
    assert _marker_rows(db_path) == []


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

        _assert_deleted_conflict(
            _post_session_response(client, ANALYST_TOKEN, run_id=RUN),
            forbidden=(TARGET_CONTENT, CONTROL_CONTENT, SUMMARY_CONTENT, target_id, episodic_id),
        )
        repeated = _post_session(client, ANALYST_TOKEN, run_id=NEW_RUN)
        assert repeated["episodic"]["memory_id"] == supplied_episodic_id
        assert _by_key(repeated, TARGET_KEY)["memory_id"] == supplied_target_id

    markers = _marker_rows(db_path)
    assert [row["source_digest"] for row in markers] == [
        SQLiteMemoryStore._source_digest(_api_owner("analyst", ANALYST_TOKEN), THREAD, RUN)
    ]


def test_delete_marker_failure_rolls_back_deletion_and_marker(
    tmp_path, fixed_memory_clock,
):
    db_path = tmp_path / "delete-marker-failure.sqlite3"
    store, memory_service = _open_memory(db_path)
    try:
        created = memory_service.record_session(
            OWNER_A, THREAD, RUN, [{"role": "user", "content": QUESTION_A}], occurred_at=T0,
        )
        episodic_id = created.episodic.memory_id
        target_id = next(item.memory_id for item in created.semantic if item.fact_key == TARGET_KEY)
        control_id = next(item.memory_id for item in created.semantic if item.fact_key == CONTROL_KEY)
        before = _owner_snapshot(store, OWNER_A)

        store._conn.execute(
            "CREATE TRIGGER block_marker_insert BEFORE INSERT ON deleted_memory_sources "
            "BEGIN SELECT RAISE(ABORT, 'marker failure'); END"
        )
        store._conn.commit()

        with pytest.raises(sqlite3.DatabaseError, match="marker failure"):
            store.delete(OWNER_A, target_id)
        assert _owner_snapshot(store, OWNER_A) == before
        assert store.get(OWNER_A, target_id) is not None
        assert store.is_source_deleted(OWNER_A, THREAD, RUN) is False
        assert store._conn.execute(
            "SELECT COUNT(*) FROM deleted_memory_sources"
        ).fetchone()[0] == 0

        store._conn.execute("DROP TRIGGER block_marker_insert")
        store._conn.commit()
        assert store.delete(OWNER_A, target_id) is True
        assert store.get(OWNER_A, target_id) is None
        assert store.get(OWNER_A, episodic_id) is not None
        assert store.get(OWNER_A, control_id) is not None
        assert store.is_source_deleted(OWNER_A, THREAD, RUN) is True

        rows = store._conn.execute(
            "SELECT source_digest, deleted_at FROM deleted_memory_sources"
        ).fetchall()
        assert len(rows) == 1
        expected_digest = SQLiteMemoryStore._source_digest(OWNER_A, THREAD, RUN)
        assert rows[0]["source_digest"] == expected_digest
        assert len(expected_digest) == 64
        marker_text = " ".join(str(value) for value in rows[0])
        for forbidden in (OWNER_A, THREAD, RUN, TARGET_CONTENT, SUMMARY_CONTENT, target_id, episodic_id):
            assert forbidden not in marker_text

        assert store.delete(OWNER_A, target_id) is False
        assert store.delete(OWNER_B, target_id) is False
        assert store.delete(OWNER_A, "missing-memory-id") is False
        assert store._conn.execute(
            "SELECT COUNT(*) FROM deleted_memory_sources"
        ).fetchone()[0] == 1
    finally:
        store.close()


def _task_report(status: str) -> AgentReport:
    return AgentReport(
        task_id=TASK_ID, status=status, stop_reason="done", sections=[TASK_SECTION],
        evidence=[], missing_tools=[], audit=[], model_calls=0, dropped_calls=0,
        elapsed_ms=0.0, input_tokens=None, output_tokens=None,
    )


def _install_task_workflow_double(monkeypatch, status: str):
    calls = []

    class _WorkflowDouble:
        def __init__(self, planner, tools, *, include_policy: bool = True):
            self.planner, self.tools, self.include_policy = planner, tools, include_policy

        def run(self, data: TaskInput, role: str, *, memory_context=None):
            calls.append({
                "task": data.model_dump(mode="json"),
                "role": role,
                "memory_context": list(memory_context or []),
            })
            return _task_report(status)

    module = ModuleType("enterprise_rag.apps.enterprise_agent.agents.workflow")
    module.AgentWorkflow = _WorkflowDouble
    monkeypatch.setitem(sys.modules, "enterprise_rag.apps.enterprise_agent.agents.workflow", module)
    return calls


def _post_task(client: TestClient, token: str, *, question: str = QUESTION_A):
    return client.post(
        "/agent/tasks", headers=_headers(token),
        json={"kind": "sales", "question": question},
    )


@pytest.mark.parametrize("status", ["completed", "partial"])
@pytest.mark.parametrize(
    "delete_summary", [False, True], ids=["delete-fact-only", "delete-summary-and-fact"],
)
def test_task_entry_replay_after_delete_returns_report_without_rebuild(
    tmp_path, fixed_memory_clock, monkeypatch, status, delete_summary,
):
    """Controlled branch: the workflow double pins task_id; real workflows do not reuse IDs."""
    db_path = tmp_path / f"job-entry-{status}-{delete_summary}.sqlite3"
    workflow_calls = _install_task_workflow_double(monkeypatch, status)

    with TestClient(_memory_app(db_path)) as client:
        first = _post_task(client, ANALYST_TOKEN)
        assert first.status_code == 200, first.text
        report = first.json()
        assert report["task_id"] == str(TASK_ID)
        assert report["status"] == status
        assert report["sections"] == [TASK_SECTION.model_dump(mode="json")]
        assert workflow_calls == [{
            "task": {"kind": "sales", "question": QUESTION_A, "day": "2026-06-01",
                     "region": "华东", "sku": "A100"},
            "role": "analyst",
            "memory_context": [],
        }]

        before = _layer_state(client, ANALYST_TOKEN)
        episodic_id = before["episodic"][0][0]
        target_id = _semantic_row(before, TARGET_KEY)[0]
        control_id = _semantic_row(before, CONTROL_KEY)[0]
        episodic_source = f"thread:{TASK_THREAD}/run:{TASK_RUN}/episodic:{episodic_id}"
        target_source = f"thread:{TASK_THREAD}/run:{TASK_RUN}/semantic:{target_id}"
        control_source = f"thread:{TASK_THREAD}/run:{TASK_RUN}/semantic:{control_id}"
        expected_episodic = (
            episodic_id, TASK_SUMMARY, episodic_source, CLOCK_NOW, CLOCK_NOW,
        )
        expected_target = (
            target_id, TARGET_KEY, TARGET_CONTENT, target_source, CLOCK_NOW, CLOCK_NOW, True,
        )
        expected_control = (
            control_id, CONTROL_KEY, CONTROL_CONTENT, control_source, CLOCK_NOW, CLOCK_NOW, True,
        )
        assert before == {
            "episodic": (expected_episodic,),
            "semantic": (expected_control, expected_target),
        }
        assert _api_context_state(client, ANALYST_TOKEN, TARGET_QUERY) == {
            "semantic": (target_id, target_source, TARGET_CONTENT),
            "episodic": (episodic_id, episodic_source, TASK_SUMMARY),
        }

        _delete(client, ANALYST_TOKEN, target_id)
        if delete_summary:
            _delete(client, ANALYST_TOKEN, episodic_id)

        after_delete = _layer_state(client, ANALYST_TOKEN)
        if delete_summary:
            assert after_delete == {"episodic": (), "semantic": (expected_control,)}
            expected_context = {}
        else:
            assert after_delete == {
                "episodic": (expected_episodic,),
                "semantic": (expected_control,),
            }
            expected_context = {"episodic": (episodic_id, episodic_source, TASK_SUMMARY)}
        assert _api_context_state(client, ANALYST_TOKEN, TARGET_QUERY) == expected_context

        conflicts = []
        real_record_session = MemoryService.record_session

        def record_session_spy(self, *args, **kwargs):
            try:
                return real_record_session(self, *args, **kwargs)
            except Exception as error:
                if type(error).__name__ == "MemorySourceDeletedError":
                    conflicts.append((args, kwargs))
                raise

        monkeypatch.setattr(MemoryService, "record_session", record_session_spy)

        for _ in range(2):
            replayed = _post_task(client, ANALYST_TOKEN)
            assert replayed.status_code == 200, replayed.text
            assert replayed.json() == report
            assert _layer_state(client, ANALYST_TOKEN) == after_delete
            assert _api_context_state(client, ANALYST_TOKEN, TARGET_QUERY) == expected_context

        assert len(conflicts) == 2
        for args, _kwargs in conflicts:
            assert args[0] == _api_owner("analyst", ANALYST_TOKEN)
            assert args[1] == TASK_THREAD
            assert args[2] == TASK_RUN

    assert [row["source_digest"] for row in _marker_rows(db_path)] == [
        SQLiteMemoryStore._source_digest(
            _api_owner("analyst", ANALYST_TOKEN), TASK_THREAD, TASK_RUN,
        )
    ]


def test_task_entry_non_delete_failure_propagates_instead_of_pseudo_success(
    tmp_path, fixed_memory_clock, monkeypatch,
):
    db_path = tmp_path / "job-entry-non-delete-failure.sqlite3"
    _install_task_workflow_double(monkeypatch, "completed")
    fail = {"enabled": True}
    real_store_record_session = SQLiteMemoryStore.record_session

    def record_session_with_injected_failure(self, *args, **kwargs):
        if fail["enabled"]:
            raise RuntimeError("injected non-delete failure")
        return real_store_record_session(self, *args, **kwargs)

    monkeypatch.setattr(SQLiteMemoryStore, "record_session", record_session_with_injected_failure)

    with TestClient(_memory_app(db_path)) as client:
        failed = _post_task(client, ANALYST_TOKEN)
        assert failed.status_code == 500, failed.text
        payload = failed.json()
        assert payload["error"]["code"] == "internal_error"
        assert "injected non-delete failure" not in failed.text
        assert "task_id" not in payload
        assert _layer_state(client, ANALYST_TOKEN) == {"episodic": (), "semantic": ()}
        assert _marker_rows(db_path) == []

        fail["enabled"] = False
        retried = _post_task(client, ANALYST_TOKEN)
        assert retried.status_code == 200, retried.text
        assert retried.json()["task_id"] == str(TASK_ID)
        assert len(_layer_state(client, ANALYST_TOKEN)["episodic"]) == 1


def test_deleted_source_blocks_direct_writes_without_partial_rows(tmp_path, fixed_memory_clock):
    from enterprise_rag.apps.enterprise_agent.memory.store import MemorySourceDeletedError

    db_path = tmp_path / "direct-write-guard.sqlite3"
    store, memory_service = _open_memory(db_path)
    try:
        created = memory_service.record_session(
            OWNER_A, THREAD, RUN, [{"role": "user", "content": QUESTION_A}], occurred_at=T0,
        )
        target_id = next(item.memory_id for item in created.semantic if item.fact_key == TARGET_KEY)
        assert store.delete(OWNER_A, target_id) is True
        before = _owner_snapshot(store, OWNER_A)

        with pytest.raises(MemorySourceDeletedError):
            store.record_session(
                OWNER_A, THREAD, RUN, SUMMARY_CONTENT, T0, CLOCK_NOW, 1, [],
            )
        with pytest.raises(MemorySourceDeletedError):
            store.save_session(OWNER_A, THREAD, RUN, SUMMARY_CONTENT, T0, CLOCK_NOW, 1)
        with pytest.raises(MemorySourceDeletedError):
            store.add_fact(
                OWNER_A,
                FactCandidate(fact_key=TARGET_KEY, content=TARGET_CONTENT),
                THREAD, RUN, T0, CLOCK_NOW,
            )
        assert _owner_snapshot(store, OWNER_A) == before

        other_run, _ = store.record_session(
            OWNER_A, THREAD, NEW_RUN, SUMMARY_CONTENT, T0, CLOCK_NOW, 1, [],
        )
        assert other_run.run_id == NEW_RUN
        other_owner, _ = store.record_session(
            OWNER_B, THREAD, RUN, SUMMARY_CONTENT, T0, CLOCK_NOW, 1, [],
        )
        assert other_owner.run_id == RUN
    finally:
        store.close()


def test_old_database_opens_without_backfilling_deletion_markers(tmp_path):
    db_path = tmp_path / "legacy-memory.sqlite3"
    with sqlite3.connect(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE episodic_memories (
                memory_id TEXT PRIMARY KEY,
                owner_id TEXT NOT NULL,
                thread_id TEXT NOT NULL,
                run_id TEXT NOT NULL,
                summary TEXT NOT NULL,
                occurred_at TEXT NOT NULL,
                created_at TEXT NOT NULL,
                turn_count INTEGER NOT NULL,
                UNIQUE (owner_id, thread_id, run_id)
            );
            CREATE TABLE semantic_memories (
                memory_id TEXT PRIMARY KEY,
                owner_id TEXT NOT NULL,
                fact_key TEXT NOT NULL,
                kind TEXT NOT NULL CHECK (kind IN ('fact', 'preference')),
                content TEXT NOT NULL,
                confidence REAL NOT NULL CHECK (confidence >= 0 AND confidence <= 1),
                source_thread_id TEXT NOT NULL,
                source_run_id TEXT NOT NULL,
                source_message_index INTEGER,
                source_excerpt TEXT,
                occurred_at TEXT NOT NULL,
                created_at TEXT NOT NULL,
                active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
                supersedes TEXT,
                superseded_by TEXT,
                invalidation_reason TEXT,
                invalidated_at TEXT,
                valid_until TEXT
            );
            """
        )
        conn.execute(
            "INSERT INTO episodic_memories "
            "(memory_id,owner_id,thread_id,run_id,summary,occurred_at,created_at,turn_count) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (
                "ep-legacy", LEGACY_OWNER, LEGACY_THREAD, LEGACY_RUN, SUMMARY_CONTENT,
                T0.isoformat(), CLOCK_NOW.isoformat(), 1,
            ),
        )
        conn.execute(
            "INSERT INTO semantic_memories "
            "(memory_id,owner_id,fact_key,kind,content,confidence,source_thread_id,"
            "source_run_id,occurred_at,created_at,active) VALUES (?,?,?,?,?,?,?,?,?,?,1)",
            (
                "sem-legacy", LEGACY_OWNER, TARGET_KEY, "preference", TARGET_CONTENT,
                0.95, LEGACY_THREAD, LEGACY_RUN, T0.isoformat(), CLOCK_NOW.isoformat(),
            ),
        )

    store = SQLiteMemoryStore(db_path)
    try:
        assert store._conn.execute(
            "SELECT COUNT(*) FROM deleted_memory_sources"
        ).fetchone()[0] == 0
        assert store.is_source_deleted(LEGACY_OWNER, LEGACY_THREAD, LEGACY_RUN) is False
        assert store.get(LEGACY_OWNER, "ep-legacy") is not None
        assert store.get(LEGACY_OWNER, "sem-legacy") is not None

        assert store.delete(LEGACY_OWNER, "sem-legacy") is True
        assert store.is_source_deleted(LEGACY_OWNER, LEGACY_THREAD, LEGACY_RUN) is True
        assert store._conn.execute(
            "SELECT COUNT(*) FROM deleted_memory_sources"
        ).fetchone()[0] == 1
        assert store.get(LEGACY_OWNER, "ep-legacy") is not None
    finally:
        store.close()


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
        assert store.is_source_deleted(OWNER_A, str(thread), str(run)) is True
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
        assert store.is_source_deleted(OWNER_A, str(thread), str(run)) is True
        assert _resume_context_state(memory_service, OWNER_A, TARGET_QUERY) == {
            "episodic": (episodic_id, episodic_source, SUMMARY_CONTENT),
        }

        service = _session_service(memory_service, row_a)
        resumed = service.resume(OWNER_A, "analyst", thread, run)
        assert resumed.run_id == run
        assert resumed.report is not None
        after_first = _owner_snapshot(store, OWNER_A)
        service.resume(OWNER_A, "analyst", thread, run)
        after_replay = _owner_snapshot(store, OWNER_A)
        assert after_first == after_replay == reopened
        assert _resume_context_state(memory_service, OWNER_A, TARGET_QUERY) == {
            "episodic": (episodic_id, episodic_source, SUMMARY_CONTENT),
        }

        other_resumed = _session_service(memory_service, row_b).resume(OWNER_B, "analyst", thread, run)
        assert other_resumed.report is not None
        assert (
            _owner_snapshot(store, OWNER_B),
            _resume_context_state(memory_service, OWNER_B, TARGET_QUERY),
        ) == other_owner_before
        assert store._conn.execute(
            "SELECT COUNT(*) FROM deleted_memory_sources"
        ).fetchone()[0] == 1
    finally:
        store.close()


def test_resume_replay_after_deleting_summary_and_fact_does_not_rebuild(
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
        assert store.is_source_deleted(OWNER_A, str(thread), str(run)) is True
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
        resumed = service.resume(OWNER_A, "analyst", thread, run)
        assert resumed.run_id == run
        assert resumed.report is not None
        after_first = _owner_snapshot(store, OWNER_A)
        service.resume(OWNER_A, "analyst", thread, run)
        after_replay = _owner_snapshot(store, OWNER_A)
        assert after_first == after_replay == reopened
        assert _resume_context_state(memory_service, OWNER_A, TARGET_QUERY) == {}
        assert _resume_context_state(memory_service, OWNER_A, "消息摘要") == {}
        assert _resume_context_state(memory_service, OWNER_A, "Alice") == {
            "semantic": (control_id, control_source, CONTROL_CONTENT),
        }

        other_resumed = _session_service(memory_service, row_b).resume(OWNER_B, "analyst", thread, run)
        assert other_resumed.report is not None
        assert (
            _owner_snapshot(store, OWNER_B),
            _resume_context_state(memory_service, OWNER_B, TARGET_QUERY),
        ) == other_owner_before
        assert store._conn.execute(
            "SELECT COUNT(*) FROM deleted_memory_sources"
        ).fetchone()[0] == 1
    finally:
        store.close()


def test_resume_replay_after_deleting_summary_only_does_not_rebuild(
    tmp_path, fixed_memory_clock,
):
    pytest.importorskip("langgraph.graph")
    thread, run = uuid4(), uuid4()
    row_a = _resume_row(thread, run, QUESTION_A)
    row_b = _resume_row(thread, run, QUESTION_B)
    db_path = tmp_path / "resume-delete-summary-only.sqlite3"

    store, memory_service = _open_memory(db_path)
    try:
        _session_service(memory_service, row_a).resume(OWNER_A, "analyst", thread, run)
        _session_service(memory_service, row_b).resume(OWNER_B, "analyst", thread, run)

        before = _owner_snapshot(store, OWNER_A)
        episodic_id = before["episodic"][0][0]
        target_id = _semantic_row(before, TARGET_KEY)[0]
        control_id = _semantic_row(before, CONTROL_KEY)[0]
        target_source = f"thread:{thread}/run:{run}/semantic:{target_id}"
        control_source = f"thread:{thread}/run:{run}/semantic:{control_id}"
        other_owner_before = (
            _owner_snapshot(store, OWNER_B),
            _resume_context_state(memory_service, OWNER_B, TARGET_QUERY),
        )

        assert memory_service.delete(OWNER_A, episodic_id) is True
        after_delete = _owner_snapshot(store, OWNER_A)
        assert after_delete["episodic"] == ()
        assert {row[0] for row in after_delete["semantic"]} == {target_id, control_id}
        assert store.is_source_deleted(OWNER_A, str(thread), str(run)) is True
    finally:
        store.close()

    store, memory_service = _open_memory(db_path)
    try:
        reopened = _owner_snapshot(store, OWNER_A)
        assert reopened["episodic"] == ()
        assert {row[0] for row in reopened["semantic"]} == {target_id, control_id}
        assert _resume_context_state(memory_service, OWNER_A, TARGET_QUERY) == {
            "semantic": (target_id, target_source, TARGET_CONTENT),
        }

        service = _session_service(memory_service, row_a)
        resumed = service.resume(OWNER_A, "analyst", thread, run)
        assert resumed.report is not None
        after_first = _owner_snapshot(store, OWNER_A)
        service.resume(OWNER_A, "analyst", thread, run)
        after_replay = _owner_snapshot(store, OWNER_A)
        assert after_first == after_replay == reopened
        assert _resume_context_state(memory_service, OWNER_A, TARGET_QUERY) == {
            "semantic": (target_id, target_source, TARGET_CONTENT),
        }
        assert _resume_context_state(memory_service, OWNER_A, "Alice") == {
            "semantic": (control_id, control_source, CONTROL_CONTENT),
        }
        assert (
            _owner_snapshot(store, OWNER_B),
            _resume_context_state(memory_service, OWNER_B, TARGET_QUERY),
        ) == other_owner_before
        assert store._conn.execute(
            "SELECT COUNT(*) FROM deleted_memory_sources"
        ).fetchone()[0] == 1
    finally:
        store.close()
