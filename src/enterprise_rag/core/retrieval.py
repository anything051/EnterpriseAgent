"""Run vector and lexical retrieval against an authorized, version-consistent snapshot."""

from dataclasses import dataclass
from math import isfinite
from time import perf_counter
from typing import ContextManager, Protocol
from uuid import UUID

from .citations import Candidate
from .documents import Scope
from .embeddings import Embedding, IndexProfile, validate_vectors
from .ranking import RetrievalMode, RetrievalTrace, RerankError, Reranker, bm25_rank, reciprocal_rank_fusion

BRANCH_LIMIT = 20
LEXICAL_CHUNK_LIMIT = 5000


def _ms(started: float) -> float:
    return round((perf_counter() - started) * 1000, 2)


class SearchSnapshot(Protocol):
    def vector_ids(self, vector: list[float], k: int) -> list[UUID]: ...
    def lexical_corpus(self, limit: int) -> list[tuple[UUID, str]]: ...
    def candidates(self, ids: list[UUID]) -> list[Candidate]: ...


class SearchStore(Protocol):
    def has_ready_documents(self, scope: Scope, profile_id: str) -> bool: ...
    def top_chunks(self, scope: Scope, profile_id: str, vector: list[float], k: int) -> list[Candidate]: ...
    def search_snapshot(self, scope: Scope, profile_id: str) -> ContextManager[SearchSnapshot]: ...


@dataclass
class SearchResult:
    candidates: list[Candidate]
    review_candidates: list[Candidate]
    trace: RetrievalTrace


class RetrievalError(Exception):
    """A retrieval branch could not run without changing the requested strategy."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class Retriever:
    def __init__(self, store: SearchStore, embedding: Embedding, profile: IndexProfile, *,
                 mode: RetrievalMode = "vector", reranker: Reranker | None = None):
        self.store = store
        self.embedding = embedding
        self.profile = profile
        self.mode = mode
        self.reranker = reranker

    def search(self, scope: Scope, question: str, k: int) -> list[Candidate]:
        return self.retrieve(scope, question, k).candidates

    def retrieve(self, scope: Scope, question: str, k: int, *, review_k: int = 0,
                 query_vector: list[float] | None = None) -> SearchResult:
        started = perf_counter()
        trace = RetrievalTrace(mode=self.mode)
        if not self.store.has_ready_documents(scope, self.profile.id):
            trace.elapsed_ms = _ms(started)
            return SearchResult([], [], trace)
        if self.mode == "bm25":
            ranked = self._bm25(scope, question, trace)
        else:
            embedding_started = perf_counter()
            vector, = validate_vectors([query_vector if query_vector is not None
                                        else self.embedding.embed_query(question)],
                                       count=1, dimension=self.profile.dimension)
            if query_vector is None:
                trace.embedding_ms = _ms(embedding_started)
            if self.mode == "vector":
                trace.strategy = "vector"
                vector_started = perf_counter()
                ranked = self.store.top_chunks(scope, self.profile.id, vector, max(k, review_k))
                trace.vector_search_ms = _ms(vector_started)
                trace.vector_ids = [item.locator.chunk_id for item in ranked]
            else:
                ranked = self._hybrid(scope, question, vector, trace)

        final = ranked[:k]
        reviewed = ranked[:review_k]
        trace.final_ids = [item.locator.chunk_id for item in final]
        trace.review_ids = [item.locator.chunk_id for item in reviewed]
        trace.elapsed_ms = _ms(started)
        return SearchResult(final, reviewed, trace)

    def _bm25(self, scope: Scope, question: str, trace: RetrievalTrace) -> list[Candidate]:
        lexical_started = perf_counter()
        with self.store.search_snapshot(scope, self.profile.id) as snapshot:
            corpus = snapshot.lexical_corpus(LEXICAL_CHUNK_LIMIT + 1)
            if len(corpus) > LEXICAL_CHUNK_LIMIT:
                raise RetrievalError("lexical_corpus_limit")
            trace.lexical_status = "applied"
            trace.lexical_ids = bm25_rank(question, corpus, BRANCH_LIMIT)
            ranked = snapshot.candidates(trace.lexical_ids)
        trace.lexical_search_ms = _ms(lexical_started)
        trace.strategy = "bm25"
        trace.rerank_status = "disabled"
        return ranked

    def _hybrid(self, scope: Scope, question: str, vector: list[float], trace: RetrievalTrace) -> list[Candidate]:
        with self.store.search_snapshot(scope, self.profile.id) as snapshot:
            vector_started = perf_counter()
            trace.vector_ids = snapshot.vector_ids(vector, BRANCH_LIMIT)
            trace.vector_search_ms = _ms(vector_started)
            lexical_started = perf_counter()
            corpus = snapshot.lexical_corpus(LEXICAL_CHUNK_LIMIT + 1)
            if len(corpus) > LEXICAL_CHUNK_LIMIT:
                trace.lexical_status = "corpus_limit"
                trace.strategy = "vector"
                trace.lexical_search_ms = _ms(lexical_started)
                candidate_started = perf_counter()
                candidates = snapshot.candidates(trace.vector_ids)
                trace.vector_search_ms += _ms(candidate_started)
                return candidates

            trace.lexical_status = "applied"
            trace.lexical_ids = bm25_rank(question, corpus, BRANCH_LIMIT)
            trace.lexical_search_ms = _ms(lexical_started)
            fusion_started = perf_counter()
            fused = reciprocal_rank_fusion(trace.vector_ids, trace.lexical_ids)[:BRANCH_LIMIT]
            pool = snapshot.candidates(fused)
            trace.fusion_ms = _ms(fusion_started)

        trace.strategy = "hybrid_rrf"
        if self.reranker is None:
            trace.rerank_status = "disabled"
            return pool
        trace.reranker = self.reranker.name
        if not pool:
            return pool

        trace.rerank_pairs = len(pool)
        rerank_started = perf_counter()
        try:
            scores = self.reranker.score(question, [item.content for item in pool])
            if len(scores) != len(pool) or not all(isfinite(score) for score in scores):
                raise RerankError("invalid_scores")
        except RerankError as error:
            trace.rerank_ms = _ms(rerank_started)
            trace.rerank_status = error.reason
            return pool

        trace.rerank_ms = _ms(rerank_started)
        trace.rerank_status = "applied"
        trace.strategy = "hybrid_reranked"
        order = sorted(range(len(pool)), key=lambda index: (-scores[index], index))
        return [pool[index] for index in order]
