"""Structured query trace, lookup, token estimates, and log redaction."""

import logging
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from enterprise_rag.api.main import create_app
from enterprise_rag.config import Settings
from enterprise_rag.core.citations import Candidate, DocumentLocator
from enterprise_rag.core.documents import Scope
from enterprise_rag.core.embeddings import IndexProfile
from enterprise_rag.core.generation import Draft, DraftClaim, GeneratedDraft
from enterprise_rag.core.observability import FileTraceStore, estimate_tokens
from enterprise_rag.core.service import RAGService

TOKEN = "obs-fixture-token-1234567890"
QUESTION = "secret-question-marker 页面置换"
ANSWER = "secret-answer-marker 答案"
DOCUMENT = "secret-document-marker LRU 页面置换优先淘汰最长时间未使用的页面。"


class StaticStore:
    def __init__(self, candidate: Candidate):
        self.candidate = candidate

    def has_ready_documents(self, _scope, _profile_id):
        return True

    def top_chunks(self, _scope, _profile_id, _vector, _k):
        return [self.candidate]


class FakeEmbedding:
    def embed_query(self, _text):
        return [1.0, 0.0]


class FakeChat:
    def generate(self, _question, _candidates):
        return GeneratedDraft(
            Draft(claims=[DraftClaim(text=ANSWER, evidence_ids=["E1"])]),
            input_tokens=12,
            output_tokens=3,
        )


class EmptyChat:
    def generate(self, _question, _candidates):
        return GeneratedDraft(Draft(claims=[]))


class FailingChat:
    def generate(self, _question, _candidates):
        raise RuntimeError("secret-error-marker")


def candidate(scope: Scope) -> Candidate:
    return Candidate(
        evidence_id="E1",
        scope_id=scope.id,
        source_id=uuid4(),
        locator=DocumentLocator(
            version_id=uuid4(), parser_profile_id="fixture", unit_id=uuid4(),
            paragraph_id="p1", start=0, end=len(DOCUMENT), chunk_id=uuid4(),
        ),
        content=DOCUMENT,
        source_text=DOCUMENT,
    )


def service(tmp_path, *, chat=None, store=None, trace_store=None) -> RAGService:
    scope = Scope("obs-app", "course")
    profile = IndexProfile("fixture", 450, "ollama", "fixture", "a" * 64, "http://fixture", 2)
    return RAGService(
        store or StaticStore(candidate(scope)), FakeEmbedding(), chat or FakeChat(), profile,
        trace_store=trace_store if trace_store is not None else FileTraceStore(tmp_path),
    )


def settings(tmp_path) -> Settings:
    return Settings(
        _env_file=None,
        app_id="obs-app",
        database_url="postgresql://fixture",
        collection_tokens={"course": TOKEN},
        chat_provider="ollama",
        chat_model="fixture",
        embedding_provider="ollama",
        embedding_model="fixture",
        embedding_revision="a" * 64,
        embedding_dimension=2,
        retrieval_mode="vector",
        validation_mode="off",
        trace_dir=tmp_path,
    )


def test_trace_records_stages_tokens_and_does_not_store_raw_text(tmp_path):
    rag = service(tmp_path)
    answer = rag.ask(Scope("obs-app", "course"), QUESTION, 1, request_id="a" * 32)

    trace = FileTraceStore(tmp_path).get(answer.trace_id)
    assert answer.trace_id == "a" * 32
    assert trace is not None
    assert trace.answer_status == "answered"
    assert trace.retrieval is not None
    assert trace.retrieval.final_ids == [rag.store.candidate.locator.chunk_id]
    assert trace.retrieval_hit_count == 1 and trace.verified_candidate_count == 1
    assert trace.generation.attempted and trace.generation.status == "succeeded"
    assert trace.generation.input_tokens == 12 and trace.generation.output_tokens == 3
    assert trace.tokens.provider_input_tokens == 12 and trace.tokens.provider_output_tokens == 3
    assert trace.tokens.estimated_input_tokens > 0
    assert trace.timings.retrieval_ms >= 0 and trace.timings.generation_ms >= 0
    assert trace.timings.total_ms >= 0

    raw = (tmp_path / f"{answer.trace_id}.json").read_text(encoding="utf-8")
    assert QUESTION not in raw
    assert ANSWER not in raw
    assert DOCUMENT not in raw
    assert trace.question_chars == len(QUESTION)


def test_trace_query_endpoint_is_authenticated_and_redacts_logs(tmp_path, caplog):
    rag = service(tmp_path, trace_store=None)
    app = create_app(settings(tmp_path), rag)
    headers = {"Authorization": f"Bearer {TOKEN}"}

    with TestClient(app) as client, caplog.at_level(logging.INFO):
        response = client.post("/questions", headers=headers, json={
            "collection_id": "course", "question": QUESTION, "k": 1,
        })
        assert response.status_code == 200, response.text
        body = response.json()
        trace_id = body["trace_id"]
        assert trace_id == response.headers["X-Trace-ID"] == response.headers["X-Request-ID"]
        assert body["answer_status"] == "answered"
        assert QUESTION not in caplog.text and ANSWER not in caplog.text

        lookup = client.get(f"/traces/{trace_id}", headers=headers)
        assert lookup.status_code == 200, lookup.text
        trace = lookup.json()
        assert trace["trace_id"] == trace_id
        assert trace["retrieval"]["final_ids"]
        assert QUESTION not in lookup.text and ANSWER not in lookup.text
        assert client.get(f"/traces/{trace_id}").status_code == 401
        assert client.get("/traces/not-a-trace", headers=headers).status_code == 404


def test_refusal_and_missing_candidates_are_traced(tmp_path):
    scope = Scope("obs-app", "course")
    rag = service(tmp_path, chat=EmptyChat())
    answer = rag.ask(scope, QUESTION, 1, request_id="b" * 32)
    trace = FileTraceStore(tmp_path).get(answer.trace_id)
    assert answer.answer_status == "insufficient_evidence"
    assert trace is not None
    assert trace.answer_status == "insufficient_evidence"
    assert trace.refusal_reason == "no_draft"
    assert trace.generation.attempted and trace.generation.status == "succeeded"

    class EmptyStore:
        def has_ready_documents(self, _scope, _profile_id):
            return False

    missing = service(tmp_path, store=EmptyStore())
    answer = missing.ask(scope, QUESTION, 1, request_id="c" * 32)
    trace = FileTraceStore(tmp_path).get(answer.trace_id)
    assert answer.refusal_reason == "no_candidates"
    assert trace is not None and trace.refusal_reason == "no_candidates"
    assert not trace.generation.attempted and trace.retrieval_hit_count == 0


def test_token_estimate_is_stable_for_cjk_and_ascii():
    assert estimate_tokens("页面置换") == 4
    assert estimate_tokens("abcdefgh") == 2
    assert estimate_tokens("") == 0


def test_failed_generation_is_traced_without_exception_message(tmp_path):
    rag = service(tmp_path, chat=FailingChat())
    with pytest.raises(RuntimeError):
        rag.ask(Scope("obs-app", "course"), QUESTION, 1, request_id="d" * 32)
    trace = FileTraceStore(tmp_path).get("d" * 32)
    assert trace is not None
    assert trace.answer_status == "error" and trace.error_code == "RuntimeError"
    assert trace.generation.status == "failed" and trace.generation.error_code == "RuntimeError"
    raw = (tmp_path / ("d" * 32 + ".json")).read_text(encoding="utf-8")
    assert "secret-error-marker" not in raw
