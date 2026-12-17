"""Production adapters for the development-only ablation (explicit live opt-in)."""

from dataclasses import asdict
from hashlib import sha256
from uuid import uuid4

import psycopg

from enterprise_rag.adapters.models import COVERAGE_PROMPT, REVIEW_PROMPT, SYSTEM_PROMPT, create_models
from enterprise_rag.adapters.postgres import PostgresStore
from enterprise_rag.adapters.reranker import ARTIFACTS, OnnxReranker
from enterprise_rag.config import Settings
from enterprise_rag.core.citations import Answer, Candidate, answer_from_draft, insufficient, verified_candidates
from enterprise_rag.core.documents import Scope
from enterprise_rag.core.generation import Draft
from enterprise_rag.core.retrieval import Retriever
from enterprise_rag.core.validation import validate_answer

from .ablation import AblationError, BRANCH_K, DATASET, FINAL_K, REVIEW_K
from .runner import _passages, _prepare
from .schema import load_dataset


class LiveBackend:
    def __init__(self, retrievals):
        self.scope = Scope(f"ablation-{uuid4().hex}", "course-dev")
        # Credentials are environment-only. Do not load .env or serialize settings.
        settings = Settings(_env_file=None, app_id=self.scope.app_id,
                            collection_tokens={self.scope.collection_id: "ablation-local-fixture-token"})
        if "hybrid_rerank" in retrievals and settings.reranker_dir is None:
            raise ValueError("RAG_RERANKER_DIR is required for hybrid_rerank")
        dataset = load_dataset(DATASET)  # Fixed original 30 questions, not expanded questions.jsonl.
        if len(dataset.questions) != 30 or any(q.split != "development" for q in dataset.questions):
            raise ValueError("Live dataset must remain development-only")
        self.reranker = None
        self.embedding, self.chat = create_models(settings)
        self.profile = settings.index_profile()
        self.store = PostgresStore(settings.database_url.get_secret_value())
        try:
            if "hybrid_rerank" in retrievals:
                self.reranker = OnnxReranker(settings.reranker_dir, settings.reranker_timeout)
            with psycopg.connect(settings.database_url.get_secret_value(), connect_timeout=5) as conn:
                database = conn.execute("SELECT current_setting('server_version'), extversion "
                                        "FROM pg_extension WHERE extname='vector'").fetchone()
            if database is None:
                raise ValueError("pgvector extension required")
            self.sources = _prepare(dataset, self.store, self.embedding, self.chat, self.profile, self.scope)
        except Exception:
            self.close()
            raise
        profile = asdict(self.profile)
        profile.pop("embedding_endpoint")
        self.metadata = {
            "kind": "production", "scope": self.scope.id, "embedding": profile,
            "database": {"postgres": database[0], "pgvector": database[1]},
            "chat": {"provider": settings.chat_provider, "model": settings.chat_model,
                     "validator": self.chat.version, "timeout_s": settings.chat_timeout},
            "rerank": {"model": self.reranker.name if self.reranker else None,
                       "sha256": ARTIFACTS if self.reranker else None, "timeout_s": settings.reranker_timeout},
            "prompts_sha256": {key: sha256(value.encode()).hexdigest() for key, value in
                               (("generate", SYSTEM_PROMPT), ("semantic", REVIEW_PROMPT), ("coverage", COVERAGE_PROMPT))},
            "generation_k": FINAL_K, "review_k": REVIEW_K, "branch_k": BRANCH_K, "rrf_constant": 60,
            "cost": "Provider token counts are not aggregated by this ablation; monetary cost unmeasured",
        }

    def retrieve(self, question, retrieval):
        mode = "hybrid" if retrieval.startswith("hybrid") else retrieval
        retriever = Retriever(self.store, self.embedding, self.profile, mode=mode,
                              reranker=self.reranker if retrieval == "hybrid_rerank" else None)
        result = retriever.retrieve(self.scope, question, FINAL_K, review_k=REVIEW_K)
        expected = {"vector": "vector", "bm25": "bm25", "hybrid": "hybrid_rrf",
                    "hybrid_rerank": "hybrid_reranked"}[retrieval]
        if result.trace.lexical_status == "corpus_limit":
            raise AblationError("lexical_corpus_limit")
        if retrieval == "hybrid_rerank" and result.trace.rerank_status != "applied":
            raise AblationError(f"rerank_{result.trace.rerank_status}")
        if result.trace.strategy != expected:
            raise AblationError("retrieval_degraded")
        for candidates in (result.candidates, result.review_candidates):
            if len(verified_candidates(candidates, self.scope.id)) != len(candidates):
                raise AblationError("invalid_candidate_scope")
        return {"candidates": [c.model_dump(mode="json") for c in result.candidates],
                "review_candidates": [c.model_dump(mode="json") for c in result.review_candidates],
                "ranked": [p.model_dump(mode="json") for p in _passages(result.review_candidates, self.sources)],
                "strategy": result.trace.strategy, "trace": result.trace.model_dump(mode="json"),
                "query_embedding_calls": int(retrieval != "bm25")}

    def generate(self, question, candidates):
        candidates = [Candidate.model_validate(c) for c in candidates]
        result = self.chat.generate(question, candidates) if candidates else None
        draft = result.draft if result else Draft(claims=[])
        # Retain unbound proposals only for gate's question-level issue checks, matching the existing runner.
        answer = (answer_from_draft(draft, candidates, self.scope.id, uuid4()) if candidates
                  else insufficient(uuid4(), "no_candidates"))
        bound = answer_from_draft(draft, candidates, self.scope.id, answer.answer_id, keep_unbound=True)
        raw = answer.model_dump(mode="json")
        raw["_gate_input"] = bound.model_dump(mode="json") if candidates else raw.copy()
        raw["_usage"] = {"input": result.input_tokens, "output": result.output_tokens} if result else None
        return raw

    def review(self, question, answer, candidates):
        candidates = [Candidate.model_validate(c) for c in candidates]
        if not candidates:
            return answer
        bound = Answer.model_validate(answer["_gate_input"])
        judgment = self.chat.review(question, bound, candidates)
        result = validate_answer(bound, candidates, judgment.claims, "gate", self.chat.version,
                                 coverage=judgment.coverage, issue=judgment.issue,
                                 review_error=judgment.review_error)
        raw = result.model_dump(mode="json")
        raw["_usage"] = {"semantic": judgment.semantic_usage.model_dump() if judgment.semantic_usage else None,
                         "coverage": judgment.coverage_usage.model_dump() if judgment.coverage_usage else None}
        return raw

    def close(self):
        if self.reranker is not None:
            self.reranker.close()
