"""Orchestrate ingest and grounded question answering independently of HTTP."""

from datetime import datetime, timezone
from hashlib import sha256
import logging
from time import perf_counter
from typing import Protocol
from uuid import UUID, uuid4

from redis.exceptions import RedisError

from .citations import Answer, ValidationMode, answer_from_draft, insufficient, verified_candidates
from .documents import (
    Build, Chunk, IngestResult, ParsedDocument, Scope, SourceView, chunk_units, parse_document,
)
from .embeddings import Embedding, EmbeddingError, IndexProfile, validate_vectors
from .generation import Chat
from .observability import (
    QueryTrace, TraceGeneration, TraceStore, TraceTimings, TraceTokens, TraceValidation,
    estimate_tokens, safe_trace_id,
)
from .ranking import Reranker, RetrievalMode
from .retrieval import Retriever, SearchStore
from .validation import EvidenceJudge, JudgmentBatch, validate_answer

logger = logging.getLogger(__name__)
EMBEDDING_BATCH_SIZE = 32
REVIEW_LIMIT = 10


def _ms(started: float) -> float:
    return round((perf_counter() - started) * 1000, 2)


def _sum_provider(values: list[int | None]) -> int | None:
    return sum(values) if values and all(value is not None for value in values) else None


class Store(SearchStore, Protocol):
    def reserve(self, scope: Scope, parsed: ParsedDocument, data: bytes,
                profile: IndexProfile, document_id: UUID | None) -> Build: ...
    def record_failure(self, index_id: UUID, code: str) -> None: ...
    def publish(self, build: Build, parsed: ParsedDocument, profile: IndexProfile,
                chunks: list[Chunk], vectors: list[list[float]]) -> bool: ...
    def source(self, scope: Scope, document_id: UUID, version_id: UUID, unit_id: UUID) -> SourceView: ...
    def highlight_source(self, scope: Scope, document_id: UUID, version_id: UUID,
                         unit_id: UUID) -> tuple[int | None, str, bytes | None]: ...
    def cache_version(self, scope: Scope, profile_id: str) -> str | None: ...


class RAGService:
    def __init__(self, store: Store, embedding: Embedding, chat: Chat, profile: IndexProfile, *,
                 retrieval_mode: RetrievalMode = "vector", reranker: Reranker | None = None,
                 validation_mode: ValidationMode = "off", judge: EvidenceJudge | None = None,
                 trace_store: TraceStore | None = None, semantic_cache=None):
        if validation_mode != "off" and judge is None:
            raise ValueError("Evidence validation requires a judge.")
        self.store = store
        self.embedding = embedding
        self.chat = chat
        self.profile = profile
        self.retriever = Retriever(store, embedding, profile, mode=retrieval_mode, reranker=reranker)
        self.validation_mode = validation_mode
        self.judge = judge
        self.trace_store = trace_store
        self.semantic_cache = semantic_cache

    def ingest(self, scope: Scope, filename: str, data: bytes, document_id: UUID | None = None) -> IngestResult:
        parsed = parse_document(filename, data)
        chunks = chunk_units(parsed.units, self.profile.chunk_chars)
        build = self.store.reserve(scope, parsed, data, self.profile, document_id)
        if build.chunk_count is not None:
            return IngestResult(build.document_id, build.version_id, build.index_id,
                                build.chunk_count, False, parsed.skipped_pages)

        vectors = []
        try:
            for start in range(0, len(chunks), EMBEDDING_BATCH_SIZE):
                batch = chunks[start:start + EMBEDDING_BATCH_SIZE]
                vectors.extend(validate_vectors(self.embedding.embed_documents([item.text for item in batch]),
                                                count=len(batch), dimension=self.profile.dimension))
        except EmbeddingError as error:
            self.store.record_failure(build.index_id, error.code)
            raise

        created = self.store.publish(build, parsed, self.profile, chunks, vectors)
        return IngestResult(build.document_id, build.version_id, build.index_id,
                            len(chunks), created, parsed.skipped_pages)

    def ask(self, scope: Scope, question: str, k: int, request_id: str | None = None, *,
            trace_id: str | None = None, query_vector: list[float] | None = None) -> Answer:
        started = perf_counter()
        trace_id = safe_trace_id(trace_id, request_id)
        answer_id = uuid4()
        review_enabled = self.validation_mode != "off"
        retrieved = None
        result = None
        failed = False
        error_code = None
        cache_embedding_ms = 0.0
        knowledge_version = None
        cache_profile_id = None
        retrieval_vector = query_vector
        generation = TraceGeneration()
        validation = TraceValidation(mode=self.validation_mode)
        try:
            if self.semantic_cache is not None and self.retriever.mode != "bm25":
                version_lookup = getattr(self.store, "cache_version", None)
                if version_lookup is not None:
                    knowledge_version = version_lookup(scope, self.profile.id)
                    if knowledge_version is not None:
                        cache_profile_id = (f"{self.profile.id}:{getattr(self.chat, 'version', 'unknown')}"
                                            f":{self.validation_mode}:{self.retriever.mode}:{k}:"
                                            f"{getattr(self.retriever.reranker, 'name', 'none')}")
                        if retrieval_vector is None:
                            embedding_started = perf_counter()
                            retrieval_vector, = validate_vectors([self.embedding.embed_query(question)], count=1,
                                                                 dimension=self.profile.dimension)
                            cache_embedding_ms = _ms(embedding_started)
                        try:
                            cached = self.semantic_cache.lookup(scope.id, cache_profile_id, knowledge_version,
                                                                retrieval_vector)
                        except RedisError as error:
                            logger.warning("semantic_cache_unavailable operation=lookup type=%s",
                                           type(error).__name__)
                        else:
                            if cached is not None:
                                logger.info("semantic_cache_hit scope=%s", scope.id)
                                result = cached.model_copy(update={"trace_id": trace_id, "cache_hit": True})
                                return result

            retrieved = self.retriever.retrieve(scope, question, k,
                                                review_k=REVIEW_LIMIT if review_enabled else 0,
                                                query_vector=retrieval_vector)
            if cache_embedding_ms:
                retrieved.trace.embedding_ms += cache_embedding_ms
                retrieved.trace.elapsed_ms += cache_embedding_ms
            candidates = list(verified_candidates(retrieved.candidates, scope.id).values())
            if not candidates:
                result = insufficient(answer_id, "no_candidates")
            else:
                generation.attempted = True
                generation.estimated_input_tokens = estimate_tokens(question, *(item.content for item in candidates))
                generation_started = perf_counter()
                try:
                    generated = self.chat.generate(question, candidates)
                except Exception as error:
                    generation.status = "failed"
                    generation.elapsed_ms = _ms(generation_started)
                    generation.error_code = getattr(error, "code", type(error).__name__)
                    raise
                generation.elapsed_ms = _ms(generation_started)
                generation.status = "succeeded"
                generation.input_tokens = generated.input_tokens
                generation.output_tokens = generated.output_tokens
                generation.estimated_output_tokens = estimate_tokens(
                    *(claim.text for claim in generated.draft.claims)
                )
                result = answer_from_draft(generated.draft, candidates, scope.id, answer_id,
                                           keep_unbound=review_enabled)
                if review_enabled and self.judge is not None:
                    validation.attempted = True
                    validation_started = perf_counter()
                    review_candidates = list(verified_candidates(retrieved.review_candidates, scope.id).values())
                    has_review_inputs = bool(review_candidates)
                    validation.estimated_input_tokens = estimate_tokens(
                        question, result.answer, *(item.content for item in review_candidates)
                    )
                    review = (self.judge.review(question, result, review_candidates) if has_review_inputs
                              else JudgmentBatch(coverage="uncertain", claims=[]))
                    validation.elapsed_ms = _ms(validation_started)
                    validation.validator_version = self.judge.version
                    validation.coverage = review.coverage
                    validation.review_error = review.review_error
                    validation.estimated_output_tokens = estimate_tokens(review.model_dump_json())
                    usages = [usage for usage in (review.semantic_usage, review.coverage_usage) if usage is not None]
                    validation.input_tokens = _sum_provider([usage.input for usage in usages])
                    validation.output_tokens = _sum_provider([usage.output for usage in usages])
                    result = validate_answer(result, review_candidates, review.claims, self.validation_mode,
                                             self.judge.version, coverage=review.coverage, issue=review.issue,
                                             review_error=review.review_error)
                    if result.verification is not None:
                        validation.claim_statuses = [claim.status for claim in result.verification.claims]
                        validation.conflict_count = len(result.verification.conflict_evidence)
                        validation.expired_count = len(result.verification.expired_evidence)

            result = result.model_copy(update={"retrieval": retrieved.trace if retrieved else None,
                                               "trace_id": trace_id})
            if (self.semantic_cache is not None and retrieval_vector is not None
                    and knowledge_version is not None and cache_profile_id is not None):
                try:
                    self.semantic_cache.store(scope.id, cache_profile_id, knowledge_version,
                                              question, retrieval_vector, result)
                except RedisError as error:
                    logger.warning("semantic_cache_unavailable operation=store type=%s", type(error).__name__)
            return result
        except Exception as error:
            failed = True
            error_code = getattr(error, "code", type(error).__name__)
            raise
        finally:
            if self.trace_store is not None:
                total_ms = _ms(started)
                answer_status = "error" if failed or result is None else result.answer_status
                refusal_reason = None if failed or result is None else result.refusal_reason
                retrieval_trace = retrieved.trace if retrieved is not None else None
                timings = TraceTimings(
                    total_ms=total_ms,
                    retrieval_ms=retrieval_trace.elapsed_ms if retrieval_trace is not None else 0.0,
                    embedding_ms=retrieval_trace.embedding_ms if retrieval_trace is not None else 0.0,
                    vector_search_ms=retrieval_trace.vector_search_ms if retrieval_trace is not None else 0.0,
                    lexical_search_ms=retrieval_trace.lexical_search_ms if retrieval_trace is not None else 0.0,
                    fusion_ms=retrieval_trace.fusion_ms if retrieval_trace is not None else 0.0,
                    rerank_ms=retrieval_trace.rerank_ms if retrieval_trace is not None else 0.0,
                    generation_ms=generation.elapsed_ms,
                    validation_ms=validation.elapsed_ms,
                )
                attempted = [stage for stage in (generation, validation) if stage.attempted]
                tokens = TraceTokens(
                    provider_input_tokens=_sum_provider([stage.input_tokens for stage in attempted]),
                    provider_output_tokens=_sum_provider([stage.output_tokens for stage in attempted]),
                    estimated_input_tokens=sum(stage.estimated_input_tokens for stage in attempted),
                    estimated_output_tokens=sum(stage.estimated_output_tokens for stage in attempted),
                )
                trace = QueryTrace(
                    trace_id=trace_id,
                    request_id=request_id,
                    recorded_at=datetime.now(timezone.utc),
                    app_id=scope.app_id,
                    collection_id=scope.collection_id,
                    k=k,
                    question_sha256=sha256(question.encode("utf-8")).hexdigest(),
                    question_chars=len(question),
                    answer_id=result.answer_id if result is not None else answer_id,
                    answer_status=answer_status,
                    refusal_reason=refusal_reason,
                    retrieval=retrieval_trace,
                    retrieval_hit_count=len(retrieval_trace.final_ids) if retrieval_trace is not None else 0,
                    verified_candidate_count=(len(verified_candidates(retrieved.candidates, scope.id))
                                              if retrieved is not None else 0),
                    cited_count=len(result.citations) if not failed and result is not None else 0,
                    generation=generation,
                    validation=validation,
                    timings=timings,
                    tokens=tokens,
                    error_code=error_code,
                )
                try:
                    self.trace_store.write(trace)
                except OSError as error:
                    logger.warning("trace_persist_failed trace_id=%s error_type=%s",
                                   trace_id, type(error).__name__)
                logger.info(
                    "query_trace trace_id=%s request_id=%s status=%s refusal_reason=%s "
                    "retrieval_hits=%d generation_status=%s total_ms=%.2f",
                    trace_id, request_id, answer_status, refusal_reason or "none",
                    trace.retrieval_hit_count, generation.status, total_ms,
                )
