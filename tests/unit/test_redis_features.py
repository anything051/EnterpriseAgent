import json
from uuid import uuid4

from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError

from enterprise_rag.adapters.redis_features import FixedWindowRateLimiter, SemanticAnswerCache
from enterprise_rag.api.main import create_app
from enterprise_rag.config import Settings
from enterprise_rag.core.citations import Answer, Citation
from enterprise_rag.core.documents import Scope
from enterprise_rag.core.embeddings import IndexProfile
from enterprise_rag.core.service import RAGService


class MemoryRedis:
    def __init__(self):
        self.values = {}
        self.sorted = {}
        self.counters = {}

    def set(self, key, value, ex=None):
        self.values[key] = value

    def delete(self, *keys):
        for key in keys:
            self.values.pop(key, None)

    def zadd(self, key, members):
        self.sorted.setdefault(key, {}).update(members)

    def zrange(self, key, start, end):
        ordered = sorted(self.sorted.get(key, {}).items(), key=lambda item: (item[1], item[0]))
        return [item[0] for item in ordered[start:end + 1 if end != -1 else None]]

    def mget(self, keys):
        return [self.values.get(key) for key in keys]

    def zrem(self, key, *members):
        for member in members:
            self.sorted.get(key, {}).pop(member, None)

    def zremrangebyrank(self, key, start, end):
        ordered = sorted(self.sorted.get(key, {}).items(), key=lambda item: (item[1], item[0]))
        stop = end + 1 if end >= 0 else len(ordered) + end + 1
        for member, _score in ordered[start:stop]:
            self.sorted[key].pop(member, None)

    def zcard(self, key):
        return len(self.sorted.get(key, {}))

    def expire(self, key, seconds):
        return True

    def eval(self, _script, _numkeys, key, _window):
        self.counters[key] = self.counters.get(key, 0) + 1
        return self.counters[key], 20


def test_semantic_cache_returns_original_citations_and_is_scoped_by_kb_and_tenant():
    redis = MemoryRedis()
    cache = SemanticAnswerCache(redis, similarity=0.9, ttl_seconds=60, max_entries=10)
    citation = Citation(citation_id=uuid4(), answer_id=uuid4(), claim_id=uuid4(), evidence_id="source-1")
    answer = Answer(answer_id=citation.answer_id, answer_status="answered", answer="原始答案。",
                    citations=[citation])
    cache.store("tenant-a:collection-a", "profile", "kb-v1", "页表保存什么？", [1.0, 0.0], answer)

    hit = cache.lookup("tenant-a:collection-a", "profile", "kb-v1", [0.95, 0.05])
    assert hit is not None
    assert hit.answer_id == answer.answer_id
    assert hit.citations == answer.citations
    assert hit.cache_hit is False
    assert cache.lookup("tenant-a:collection-a", "profile", "kb-v2", [1.0, 0.0]) is None
    assert cache.lookup("tenant-b:collection-a", "profile", "kb-v1", [1.0, 0.0]) is None
    assert cache.lookup("tenant-a:collection-a", "profile", "kb-v1", [0.0, 1.0]) is None


def test_semantic_cache_evicts_payloads_past_namespace_capacity():
    redis = MemoryRedis()
    cache = SemanticAnswerCache(redis, similarity=0.9, ttl_seconds=60, max_entries=1)
    first = Answer(answer_id=uuid4(), answer_status="answered", answer="first")
    second = Answer(answer_id=uuid4(), answer_status="answered", answer="second")
    cache.store("tenant", "profile", "kb", "first question", [1.0, 0.0], first)
    cache.store("tenant", "profile", "kb", "second question", [0.0, 1.0], second)
    assert cache.lookup("tenant", "profile", "kb", [1.0, 0.0]) is None
    assert cache.lookup("tenant", "profile", "kb", [0.0, 1.0]).answer_id == second.answer_id


def test_fixed_window_rate_limit_counts_and_resets_by_window():
    limiter = FixedWindowRateLimiter(MemoryRedis(), requests=2, window_seconds=10)
    assert limiter.check("principal:ip", now=101)[0:2] == (True, 1)
    assert limiter.check("principal:ip", now=102)[0:2] == (True, 0)
    assert limiter.check("principal:ip", now=103)[0] is False
    assert limiter.check("principal:ip", now=110)[0:2] == (True, 1)


class ReadyEmptyStore:
    def has_ready_documents(self, _scope, _profile_id):
        return True

    def cache_version(self, _scope, _profile_id):
        return "kb-v1"

    def top_chunks(self, _scope, _profile_id, _vector, _k):
        return []


class Embedding:
    def embed_query(self, _question):
        return [1.0, 0.0]


class BrokenLookupCache:
    def lookup(self, *_args):
        raise ConnectionError("redis unavailable")

    def store(self, *_args):
        return None


def test_rag_degrades_to_direct_answer_when_cache_is_unavailable(caplog):
    profile = IndexProfile("parser", 200, "test", "embedding", "rev", "local", 2)
    service = RAGService(ReadyEmptyStore(), Embedding(), object(), profile,
                         semantic_cache=BrokenLookupCache())
    answer = service.ask(Scope("app", "collection"), "question", 2)
    assert answer.answer_status == "insufficient_evidence"
    assert answer.cache_hit is False
    assert "semantic_cache_unavailable operation=lookup" in caplog.text


def test_rag_semantic_hit_preserves_citations_and_records_current_trace_without_retrieval():
    profile = IndexProfile("parser", 200, "test", "embedding", "rev", "local", 2)
    citation = Citation(citation_id=uuid4(), answer_id=uuid4(), claim_id=uuid4(), evidence_id="source-1")
    cached_answer = Answer(answer_id=citation.answer_id, answer_status="answered", answer="cached",
                           citations=[citation])

    class HitCache:
        def lookup(self, *_args):
            return cached_answer

        def store(self, *_args):
            raise AssertionError("cache hit should not be written again")

    class TraceRecorder:
        def __init__(self):
            self.records = []

        def write(self, record):
            self.records.append(record)

    trace_recorder = TraceRecorder()
    service = RAGService(ReadyEmptyStore(), Embedding(), object(), profile,
                         semantic_cache=HitCache(), trace_store=trace_recorder)

    def unexpected_retrieval(*_args, **_kwargs):
        raise AssertionError("semantic cache hit should bypass retrieval")

    service.retriever.retrieve = unexpected_retrieval
    answer = service.ask(Scope("app", "collection"), "nearby question", 2,
                         request_id="a" * 32, trace_id="b" * 32)
    assert answer.cache_hit is True
    assert answer.answer_id == cached_answer.answer_id
    assert answer.citations == cached_answer.citations
    assert answer.trace_id == "b" * 32
    assert len(trace_recorder.records) == 1
    assert trace_recorder.records[0].trace_id == answer.trace_id


def test_question_rate_limit_uses_uniform_error_envelope():
    settings = Settings(
        _env_file=None,
        database_url="postgresql://localhost/unused",
        collection_tokens={"course": "01-course-fixture-token-aaaaaaaa"},
        chat_provider="ollama", chat_model="test-chat",
        embedding_provider="ollama", embedding_model="test-embedding",
        embedding_revision="a" * 64, embedding_dimension=3,
        rate_limit_requests=1, rate_limit_window_seconds=60,
    )

    class AnsweringService:
        semantic_cache = None

        def ask(self, *_args):
            return Answer(answer_id=uuid4(), answer_status="insufficient_evidence", answer="证据不足。")

    app = create_app(settings, AnsweringService(), redis_client=MemoryRedis())
    with TestClient(app) as client:
        headers = {"Authorization": "Bearer 01-course-fixture-token-aaaaaaaa"}
        body = {"collection_id": "course", "question": "question"}
        assert client.post("/questions", headers=headers, json=body).status_code == 200
        blocked = client.post("/questions", headers=headers, json=body)
    assert blocked.status_code == 429
    assert blocked.json()["error"]["code"] == "rate_limit_exceeded"
    assert blocked.json()["request_id"] == blocked.headers["x-request-id"]
    assert blocked.headers["retry-after"]


def test_question_rate_limit_fails_open_when_redis_is_down():
    class DownRedis:
        def eval(self, *_args):
            raise ConnectionError("redis unavailable")

    settings = Settings(
        _env_file=None,
        database_url="postgresql://localhost/unused",
        collection_tokens={"course": "01-course-fixture-token-aaaaaaaa"},
        chat_provider="ollama", chat_model="test-chat",
        embedding_provider="ollama", embedding_model="test-embedding",
        embedding_revision="a" * 64, embedding_dimension=3,
    )

    class AnsweringService:
        semantic_cache = None

        def ask(self, *_args):
            return Answer(answer_id=uuid4(), answer_status="insufficient_evidence", answer="证据不足。")

    app = create_app(settings, AnsweringService(), redis_client=DownRedis())
    with TestClient(app) as client:
        response = client.post("/questions", headers={"Authorization": "Bearer 01-course-fixture-token-aaaaaaaa"},
                               json={"collection_id": "course", "question": "question"})
    assert response.status_code == 200
    assert json.loads(response.text)["cache_hit"] is False
