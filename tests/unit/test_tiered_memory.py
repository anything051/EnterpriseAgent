from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from enterprise_rag.apps.enterprise_agent.api import create_enterprise_app
from enterprise_rag.apps.enterprise_agent.contracts import AgentReport, TaskInput
from enterprise_rag.apps.enterprise_agent.memory import (
    MemoryService, RuleBasedMemoryExtractor, SQLiteMemoryStore, fact_key, relevance_score,
    select_relevant_memories,
)
from enterprise_rag.apps.enterprise_agent.memory.evaluate import run_evaluation
from enterprise_rag.config import Settings

ANALYST = "memory-analyst-fixture-token-000000000000"
VIEWER = "memory-viewer-fixture-token-00000000000000"


def test_fact_key_groups_conflicts_but_separates_topics():
    assert fact_key("preference", "简洁回答") == fact_key("preference", "详细回答")
    assert fact_key("preference", "喝咖啡") != fact_key("preference", "徒步旅行")
    assert fact_key("identity", "Alice") == fact_key("identity", "Bob")
    assert fact_key("fact", "仓库盘点差异须在24小时内登记") == fact_key("fact", "仓库盘点差异须在48小时内登记")


def test_rule_extractor_summarizes_and_extracts_user_facts_only():
    extractor = RuleBasedMemoryExtractor()
    result = extractor.extract([
        {"role": "user", "content": "请记住：以后回答风格是简洁。"},
        {"role": "assistant", "content": "已记录。"},
        {"role": "user", "content": "仓库差异登记时限是什么？"},
    ])
    assert "请记住" in result.summary
    assert len(result.facts) == 1
    assert result.facts[0].kind == "preference"
    assert result.facts[0].fact_key == "preference:response_style"
    assert result.facts[0].confidence == 0.95


def test_conflict_supersedes_without_deleting_history():
    store = SQLiteMemoryStore(":memory:")
    service = MemoryService(store)
    try:
        first = service.record_session(
            "owner", "thread-1", "run-1",
            [{"role": "user", "content": "请记住：以后回答风格是简洁。"}],
            occurred_at=datetime(2026, 6, 1, 9, tzinfo=timezone.utc),
        )
        second = service.record_session(
            "owner", "thread-2", "run-2",
            [{"role": "user", "content": "我更喜欢详细回答。"}],
            occurred_at=datetime(2026, 6, 2, 9, tzinfo=timezone.utc),
        )
        old_id = first.semantic[0].memory_id
        new_id = second.semantic[0].memory_id
        assert second.superseded[0].memory_id == old_id
        all_facts = store.list_semantic("owner", include_inactive=True)
        assert len(all_facts) == 2
        active = next(item for item in all_facts if item.active)
        inactive = next(item for item in all_facts if not item.active)
        assert active.memory_id == new_id
        assert active.supersedes == old_id
        assert inactive.memory_id == old_id
        assert inactive.superseded_by == new_id
        assert inactive.invalidation_reason == "superseded"
        assert "简洁" in inactive.content
        context = service.context("owner", "我之前偏好的回答风格是什么？")
        assert any("详细" in item.content and item.tier == "semantic" for item in context.items)
        assert all("简洁" not in item.content for item in context.items)
        assert all(item.source for item in context.items)
    finally:
        store.close()


def test_expired_fact_is_retained_but_not_injected():
    store = SQLiteMemoryStore(":memory:")
    service = MemoryService(store)
    try:
        occurred = datetime(2026, 6, 1, 9, tzinfo=timezone.utc)
        result = service.record_session(
            "owner", "thread-exp", "run-exp",
            [{"role": "user", "content": "事实：仓库值班负责人是张敏。"}],
            occurred_at=occurred,
            explicit_facts=[{
                "kind": "fact", "fact_key": "fact:duty_owner", "content": "仓库值班负责人是张敏",
                "confidence": 0.9, "valid_until": occurred - timedelta(days=1),
            }],
        )
        assert not result.semantic[0].active
        assert result.semantic[0].invalidation_reason == "expired"
        all_facts = store.list_semantic("owner", include_inactive=True)
        assert all_facts[0].active is False
        assert service.context("owner", "仓库值班负责人是谁？").items == []
    finally:
        store.close()


def test_relevance_filter_and_source_labels():
    record = {"tier": "semantic", "content": "用户偏好简洁回答", "fact_key": "preference:response_style"}
    assert relevance_score("库存 A100", record) == 0
    assert select_relevant_memories([record], "", limit=5) == []
    assert select_relevant_memories([record], "库存 A100", limit=5) == []
    selected = select_relevant_memories([record], "我的回答风格是什么？", limit=5)
    assert selected and selected[0]["content"] == "用户偏好简洁回答"


def test_owner_isolation_and_user_delete():
    store = SQLiteMemoryStore(":memory:")
    service = MemoryService(store)
    try:
        first = service.record_session("alice", "t-a", "r-a", [{"role": "user", "content": "我叫 Alice。"}])
        second = service.record_session("bob", "t-b", "r-b", [{"role": "user", "content": "我叫 Bob。"}])
        alice_id = first.semantic[0].memory_id
        assert service.get("alice", alice_id) is not None
        assert service.get("bob", alice_id) is None
        assert service.delete("bob", alice_id) is False
        assert service.delete("alice", alice_id) is True
        assert service.get("alice", alice_id) is None
        assert service.get("bob", second.semantic[0].memory_id) is not None
    finally:
        store.close()


def test_working_memory_tier_is_injected_with_source():
    store = SQLiteMemoryStore(":memory:")
    service = MemoryService(store)
    try:
        service.record_session("owner", "old-thread", "old-run", [{"role": "user", "content": "历史会话摘要：华东销售。"}])
        working = [{
            "run_id": "current-run", "status": "completed",
            "started_at": "2026-06-03T09:00:00+00:00",
            "task": {"kind": "sales", "question": "当前会话查询华东销售"},
        }]
        context = service.context("owner", "华东销售", thread_id="current-thread", working=working)
        assert any(item.tier == "working" and "thread:current-thread/run:current-run/working" == item.source
                   for item in context.items)
        assert any(item.tier == "episodic" for item in context.items)
    finally:
        store.close()


def _memory_app(store: SQLiteMemoryStore | None = None, *, memory_db_path=None):
    settings = Settings(
        _env_file=None,
        database_url="postgresql://unused",
        app_id="tiered-memory-test",
        collection_tokens={"operator": ANALYST},
        chat_provider="ollama",
        chat_model="unused",
        embedding_provider="ollama",
        embedding_model="unused",
        embedding_revision="a" * 64,
        embedding_dimension=3,
    )
    return create_enterprise_app(
        settings, object(), tools=object(), planner=lambda *_: None,
        analyst_token=ANALYST, viewer_token=VIEWER,
        enable_sessions=False, include_policy=False,
        memory_store=store, memory_db_path=memory_db_path,
    )


def test_owned_memory_store_closes_on_shutdown(tmp_path, monkeypatch):
    closed = []
    original_close = SQLiteMemoryStore.close

    def close(self):
        closed.append(self.path)
        original_close(self)

    monkeypatch.setattr(SQLiteMemoryStore, "close", close)
    path = tmp_path / "owned-memory.sqlite3"
    app = _memory_app(memory_db_path=path)
    with TestClient(app) as client:
        assert client.get("/agent/memories").status_code == 401
    assert closed == [str(path)]


def test_memory_db_path_env_is_respected(tmp_path, monkeypatch):
    path = tmp_path / "env-memory.sqlite3"
    monkeypatch.setenv("ENTERPRISE_MEMORY_DB_PATH", str(path))
    with TestClient(_memory_app()):
        pass
    assert path.exists()


def test_memory_api_lifecycle_and_owner_scope():
    store = SQLiteMemoryStore(":memory:")
    app = _memory_app(store)
    analyst = {"Authorization": f"Bearer {ANALYST}"}
    viewer = {"Authorization": f"Bearer {VIEWER}"}
    try:
        with TestClient(app) as client:
            assert client.get("/agent/memories").status_code == 401
            created = client.post("/agent/memories/sessions", headers=analyst, json={
                "thread_id": "api-thread", "run_id": "api-run",
                "messages": [
                    {"role": "user", "content": "请记住：以后回答风格是简洁。"},
                    {"role": "assistant", "content": "已记录。"},
                ],
            })
            assert created.status_code == 201, created.text
            payload = created.json()
            assert payload["semantic"][0]["fact_key"] == "preference:response_style"
            assert payload["semantic"][0]["source"].startswith("thread:api-thread/run:api-run/semantic:")

            listed = client.get("/agent/memories", headers=analyst)
            assert listed.status_code == 200
            assert len(listed.json()["semantic"]) == 1
            assert client.get("/agent/memories", headers=viewer).json()["semantic"] == []

            context = client.get("/agent/memories/context", headers=analyst,
                                 params={"query": "回答风格是什么？"})
            assert context.status_code == 200
            assert context.json()["items"][0]["source"].startswith("thread:api-thread/run:api-run/")

            semantic_id = payload["semantic"][0]["memory_id"]
            episodic_id = payload["episodic"]["memory_id"]
            assert client.delete(f"/agent/memories/{semantic_id}", headers=viewer).status_code == 404
            assert client.delete(f"/agent/memories/{semantic_id}", headers=analyst).status_code == 204
            assert client.get(f"/agent/memories/{semantic_id}", headers=analyst).status_code == 404
            assert client.delete(f"/agent/memories/{episodic_id}", headers=analyst).status_code == 204
            assert client.get("/agent/memories/context", headers=analyst,
                              params={"query": "回答风格是什么？"}).json()["items"] == []
    finally:
        store.close()


def test_committed_benchmark_has_at_least_20_questions_and_passes():
    result = run_evaluation()
    assert result["question_count"] >= 20
    assert result["conflict_cases"] >= 1
    assert result["expiry_cases"] >= 1
    assert result["recall_accuracy"] >= 0.9
    assert result["conflict_accuracy"] >= 0.9
    assert result["expiry_accuracy"] >= 0.9
    assert result["failures"] == []


def test_out_of_order_older_fact_does_not_overwrite_newer():
    store = SQLiteMemoryStore(":memory:")
    service = MemoryService(store)
    try:
        newer = service.record_session(
            "owner", "new-thread", "new-run", [{"role": "user", "content": "我更喜欢详细回答。"}],
            occurred_at=datetime(2026, 6, 2, 9, tzinfo=timezone.utc),
        )
        older = service.record_session(
            "owner", "old-thread", "old-run", [{"role": "user", "content": "我偏好简洁回答。"}],
            occurred_at=datetime(2026, 6, 1, 9, tzinfo=timezone.utc),
        )
        active = [item for item in store.list_semantic("owner") if item.active]
        assert len(active) == 1
        assert active[0].memory_id == newer.semantic[0].memory_id
        historical = next(item for item in store.list_semantic("owner", include_inactive=True)
                          if item.memory_id == older.semantic[0].memory_id)
        assert historical.active is False
        assert historical.superseded_by == newer.semantic[0].memory_id
        assert historical.invalidation_reason == "superseded_by_newer"
    finally:
        store.close()


def test_record_session_is_idempotent_for_retries():
    store = SQLiteMemoryStore(":memory:")
    service = MemoryService(store)
    try:
        messages = [{"role": "user", "content": "请记住：以后回答风格是简洁。"}]
        first = service.record_session("owner", "thread", "run", messages)
        second = service.record_session("owner", "thread", "run", messages)
        assert second.episodic.memory_id == first.episodic.memory_id
        assert second.semantic[0].memory_id == first.semantic[0].memory_id
        assert len(store.list_episodic("owner")) == 1
        assert len(store.list_semantic("owner", include_inactive=True)) == 1
    finally:
        store.close()


def test_session_service_hooks_record_memory_when_langgraph_is_available():
    pytest.importorskip("langgraph.graph")
    from enterprise_rag.apps.enterprise_agent.agents.sessions import SessionService

    store = SQLiteMemoryStore(":memory:")
    service = object.__new__(SessionService)
    service.memory_service = MemoryService(store)
    try:
        report = AgentReport(
            task_id=uuid4(), status="completed", stop_reason="done", sections=[], evidence=[],
            missing_tools=[], audit=[], model_calls=0, dropped_calls=0, elapsed_ms=0.0,
            input_tokens=None, output_tokens=None,
        )
        service._record_memory(
            "owner", uuid4(), uuid4(),
            TaskInput(kind="sales", question="请记住：以后回答风格是简洁。"),
            report,
        )
        assert len(store.list_episodic("owner")) == 1
        assert len(store.list_semantic("owner")) == 1
    finally:
        store.close()


def test_workflow_injects_sourced_memory_context_when_langgraph_is_available():
    pytest.importorskip("langgraph.graph")
    import json

    from langchain_core.messages import AIMessage
    from enterprise_rag.apps.enterprise_agent.agents.workflow import AgentWorkflow
    from enterprise_rag.apps.enterprise_agent.contracts import SQLEvidence, SalesData, sales_summary
    from enterprise_rag.apps.enterprise_agent.tools import content_digest

    class Tools:
        def execute(self, params):
            data = SalesData(order_count=1, units=2, revenue_cents=300)
            return SQLEvidence(evidence_id="proof", parameters=params, data=data, content_hash=content_digest(data))

    seen = []

    def planner(messages, _tools):
        seen.append(json.loads(messages[-1].content))
        return AIMessage(content="", tool_calls=[{
            "id": "call-1", "name": "sales_summary",
            "args": {"day": "2026-06-01", "region": "华东"},
        }])

    context = [{"tier": "semantic", "content": "用户偏好简洁回答", "source": "thread:t/run:r/semantic:m1"}]
    report = AgentWorkflow(planner, Tools(), include_policy=False).run(
        TaskInput(kind="sales", question="查询销售"), "analyst", memory_context=context,
    )
    assert report.status == "completed"
    assert seen[0]["memory_context"] == context
