"""Exercise branch isolation without a database or model service."""

from contextlib import contextmanager
from uuid import UUID

import pytest

from enterprise_rag.core.citations import Candidate, DocumentLocator
from enterprise_rag.core.documents import Scope
from enterprise_rag.core.embeddings import IndexProfile
from enterprise_rag.core.retrieval import RetrievalError, Retriever


class NoEmbedding:
    def embed_query(self, text):
        raise AssertionError("BM25 retrieval must not call the embedding model")


class LexicalStore:
    def __init__(self, *, ready=True):
        self.ready = ready
        self.lexical_limits = []
        self.scope_profiles = []
        self.items = [self.candidate(number, content) for number, content in enumerate([
            "TCP 接收窗口用于流量控制。", "UDP 无连接。", "TCP 接收窗口由接收方通告。",
        ], 1)]

    @staticmethod
    def candidate(number, text):
        chunk_id = UUID(int=number)
        return Candidate(
            evidence_id=f"E{number}", scope_id="test:course", source_id=UUID(int=100),
            locator=DocumentLocator(version_id=UUID(int=101), parser_profile_id="fixture",
                                    unit_id=UUID(int=100 + number), paragraph_id=f"p{number}",
                                    start=0, end=len(text), chunk_id=chunk_id),
            content=text, source_text=text,
        )

    def has_ready_documents(self, scope, profile_id):
        self.scope_profiles.append((scope, profile_id))
        return self.ready

    @contextmanager
    def search_snapshot(self, scope, profile_id):
        self.scope_profiles.append((scope, profile_id))
        yield self

    def vector_ids(self, vector, k):
        raise AssertionError("BM25 retrieval must not query vector IDs")

    def top_chunks(self, scope, profile_id, vector, k):
        raise AssertionError("BM25 retrieval must not query vector chunks")

    def lexical_corpus(self, limit):
        self.lexical_limits.append(limit)
        return [(item.locator.chunk_id, item.content) for item in self.items[:limit]]

    def candidates(self, ids):
        return [next(item for item in self.items if item.locator.chunk_id == key) for key in ids]


def profile():
    return IndexProfile("fixture", 500, "fixture", "fixture", "1", "offline", 3)


def test_bm25_only_retrieves_lexical_matches_without_embedding_or_vector_branch():
    store = LexicalStore()
    scope = Scope("test", "course")
    index = profile()
    result = Retriever(store, NoEmbedding(), index, mode="bm25").retrieve(
        scope, "TCP 接收窗口", 1, review_k=2,
    )
    assert len(result.candidates) == 1
    assert len(result.review_candidates) == 2
    assert all("TCP" in item.content for item in result.review_candidates)
    assert result.trace.mode == result.trace.strategy == "bm25"
    assert result.trace.lexical_status == "applied"
    assert result.trace.rerank_status == "disabled"
    assert not result.trace.vector_ids
    assert result.trace.final_ids == [result.candidates[0].locator.chunk_id]
    assert result.trace.review_ids == result.trace.lexical_ids
    assert store.scope_profiles == [(scope, index.id), (scope, index.id)]


def test_bm25_only_returns_empty_for_no_lexical_match_or_empty_scope():
    store = LexicalStore()
    retriever = Retriever(store, NoEmbedding(), profile(), mode="bm25")
    unmatched = retriever.retrieve(Scope("test", "course"), "missingtoken", 5)
    assert not unmatched.candidates
    assert unmatched.trace.strategy == "bm25"
    assert unmatched.trace.lexical_status == "applied"
    store.ready = False
    empty = retriever.retrieve(Scope("test", "course"), "TCP", 5)
    assert not empty.candidates
    assert empty.trace.strategy == "none"
    assert len(store.lexical_limits) == 1


def test_bm25_only_fails_explicitly_when_corpus_exceeds_limit(monkeypatch):
    monkeypatch.setattr("enterprise_rag.core.retrieval.LEXICAL_CHUNK_LIMIT", 2)
    store = LexicalStore()
    with pytest.raises(RetrievalError, match="lexical_corpus_limit") as caught:
        Retriever(store, NoEmbedding(), profile(), mode="bm25").retrieve(Scope("test", "course"), "TCP", 1)
    assert caught.value.code == "lexical_corpus_limit"
    assert store.lexical_limits == [3]
