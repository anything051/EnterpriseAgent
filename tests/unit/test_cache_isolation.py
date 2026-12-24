"""Service-layer semantic cache isolation with synthetic in-memory doubles."""

from dataclasses import dataclass
import hashlib
import math
from uuid import NAMESPACE_URL, uuid4, uuid5

import pytest

from enterprise_rag.adapters.redis_features import SemanticAnswerCache
from enterprise_rag.core.citations import Answer, Candidate, Citation, DocumentLocator
from enterprise_rag.core.documents import Scope
from enterprise_rag.core.embeddings import IndexProfile
from enterprise_rag.core.generation import Draft, DraftClaim, GeneratedDraft
from enterprise_rag.core.service import RAGService
from enterprise_rag.core.validation import ClaimJudgment, EvidenceJudgment, JudgmentBatch

QUESTION = "缓存隔离验证问题"
CANONICAL_SCOPE = Scope("app-a", "collection-a")
CANONICAL_PROFILE = IndexProfile("parser", 200, "test", "embedding", "rev-1", "local", 2)
CANONICAL_VERSION = "kb-v1"
CANONICAL_VECTOR = [1.0, 0.0]


class MemoryRedis:
    def __init__(self):
        self.values = {}
        self.sorted = {}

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


def _unit(cosine: float) -> list[float]:
    return [cosine, math.sqrt(max(0.0, 1.0 - cosine * cosine))]


def _answer(text: str) -> Answer:
    answer_id = uuid4()
    claim_id = uuid4()
    citation = Citation(citation_id=uuid4(), answer_id=answer_id, claim_id=claim_id,
                        evidence_id="E-direct")
    return Answer(answer_id=answer_id, answer_status="answered", answer=text, citations=[citation])


def _evidence_ids(answer: Answer) -> set[str]:
    return {item.evidence_id for item in answer.evidence}


def _citation_ids(answer: Answer) -> set[str]:
    return {item.citation_id for item in answer.citations}


class SyntheticEmbedding:
    def __init__(self, vector):
        self.vector = list(vector)

    def embed_query(self, _question):
        return list(self.vector)

    def embed_documents(self, texts):
        return [list(self.vector) for _ in texts]


class SyntheticChat:
    def __init__(self, version="synthetic-chat-v1"):
        self.version = version
        self.calls = 0

    def generate(self, _question, candidates):
        self.calls += 1
        claims = [
            DraftClaim(text=f"[{self.version}] {item.evidence_id} :: {item.content}",
                       evidence_ids=[item.evidence_id])
            for item in candidates
        ]
        return GeneratedDraft(Draft(claims=claims), input_tokens=1, output_tokens=1)


class SyntheticReranker:
    def __init__(self, name="synthetic-rerank"):
        self.name = name

    def score(self, _question, passages):
        return [float(index) for index in range(len(passages))]


class SyntheticJudge:
    version = "synthetic-judge-v1"

    def review(self, _question, answer, candidates):
        allowed = {item.evidence_id: item for item in candidates}
        claims = []
        for number, claim in enumerate(answer.claims, 1):
            cited = [item for item in answer.citations if item.claim_id == claim.claim_id]
            evidence = [
                EvidenceJudgment(evidence_id=item.evidence_id, status="supported",
                                 quote=allowed[item.evidence_id].content)
                for item in cited if item.evidence_id in allowed
            ]
            claims.append(ClaimJudgment(number=number, status="supported", evidence=evidence,
                                        conflict_ids=[]))
        return JudgmentBatch(claims=claims, coverage="complete", issue=None)


def _candidate(scope, parser_profile_id, content, key, index):
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:10]
    return Candidate(
        evidence_id=f"E-{digest}-{index}",
        scope_id=scope.id,
        source_id=uuid5(NAMESPACE_URL, f"{key}|source"),
        locator=DocumentLocator(
            version_id=uuid5(NAMESPACE_URL, f"{key}|version"),
            parser_profile_id=parser_profile_id,
            unit_id=uuid5(NAMESPACE_URL, f"{key}|unit-{index}"),
            page=1,
            paragraph_id=f"p{index}",
            start=0,
            end=len(content),
            chunk_id=uuid5(NAMESPACE_URL, f"{key}|chunk-{index}"),
        ),
        content=content,
        source_text=content,
    )


class SyntheticSnapshot:
    def __init__(self, candidates, lexical_candidates):
        self._candidates = candidates
        self._lexical = lexical_candidates

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def vector_ids(self, _vector, _k):
        return [item.locator.chunk_id for item in self._candidates]

    def lexical_corpus(self, _limit):
        return [(item.locator.chunk_id, item.content) for item in self._lexical]

    def candidates(self, ids):
        by_id = {item.locator.chunk_id: item for item in self._candidates}
        return [by_id[item] for item in ids if item in by_id]


class SyntheticStore:
    def __init__(self, version=CANONICAL_VERSION):
        self.version = version
        self.top_chunks_calls = 0
        self.snapshot_calls = 0

    def cache_version(self, _scope, _profile_id):
        return self.version

    def has_ready_documents(self, _scope, _profile_id):
        return True

    def _candidates(self, scope, profile_id):
        key = f"{scope.id}|{profile_id[:12]}|{self.version}"
        items = []
        for index in range(3):
            content = f"证据[{key}|{index}]"
            if index == 2:
                content = f"{QUESTION} {content}"
            items.append(_candidate(scope, "parser", content, key, index))
        return items

    def top_chunks(self, scope, profile_id, _vector, k):
        self.top_chunks_calls += 1
        return self._candidates(scope, profile_id)[:k]

    def search_snapshot(self, scope, profile_id):
        self.snapshot_calls += 1
        candidates = self._candidates(scope, profile_id)
        return SyntheticSnapshot(candidates, candidates[2:])


@dataclass(frozen=True)
class GoldCase:
    question: str
    vector: tuple[float, float]
    expected: str


GOLD_UPPER_FACT = "合成事实：A 的配额上限是 100 元。"
GOLD_LOWER_FACT = "合成事实：A 的配额下限是 10 元。"
# 同一合成事实集下，按问句绑定固定向量与独立预期答案：
# - canonical 为预热问句，向量 [1.0, 0.0]；
# - antonym 问相反属性（下限），固定向量与 canonical 余弦 0.98（>= 0.92，误命中），
#   互斥预期为 GOLD_LOWER_FACT；
# - synonym 为同义改写（"最多" 即 "上限"），固定向量与 canonical 余弦 0.90（< 0.92，漏命中），
#   一致预期为 GOLD_UPPER_FACT。
GOLD_CASES = {
    "canonical": GoldCase("A 的配额上限是多少？", (1.0, 0.0), GOLD_UPPER_FACT),
    "antonym": GoldCase("A 的配额下限是多少？", tuple(_unit(0.98)), GOLD_LOWER_FACT),
    "synonym": GoldCase("A 最多能有多少配额？", tuple(_unit(0.90)), GOLD_UPPER_FACT),
}


class QuestionVectorEmbedding:
    """Bind one fixed query vector per synthetic question; never derive it from answers."""

    def __init__(self, cases=GOLD_CASES):
        self._vectors = {case.question: list(case.vector) for case in cases.values()}

    def embed_query(self, question):
        return list(self._vectors[question])

    def embed_documents(self, texts):
        return [list(self._vectors.get(text, [0.0, 1.0])) for text in texts]


class GoldStandardStore:
    """Same synthetic fact set for every phrasing, so only question/vector differ."""

    def __init__(self):
        self.version = CANONICAL_VERSION
        self.top_chunks_calls = 0
        self.snapshot_calls = 0

    def cache_version(self, _scope, _profile_id):
        return self.version

    def has_ready_documents(self, _scope, _profile_id):
        return True

    def _candidates(self, scope):
        return [
            _candidate(scope, "parser", GOLD_UPPER_FACT, "gold-fact", 0),
            _candidate(scope, "parser", GOLD_LOWER_FACT, "gold-fact", 1),
        ]

    def top_chunks(self, scope, _profile_id, _vector, k):
        self.top_chunks_calls += 1
        return self._candidates(scope)[:k]

    def search_snapshot(self, scope, _profile_id):
        self.snapshot_calls += 1
        candidates = self._candidates(scope)
        return SyntheticSnapshot(candidates, candidates)


class GoldStandardChat:
    """Answer from the matching synthetic fact; generation count exposes hit vs miss."""

    version = "gold-chat-v1"

    def __init__(self):
        self.calls = 0

    def generate(self, question, candidates):
        self.calls += 1
        asks_upper = any(token in question for token in ("上限", "最多", "最高"))
        target = GOLD_UPPER_FACT if asks_upper else GOLD_LOWER_FACT
        match = next(item for item in candidates if item.content == target)
        draft = Draft(claims=[DraftClaim(text=match.content, evidence_ids=[match.evidence_id])])
        return GeneratedDraft(draft, input_tokens=1, output_tokens=1)


def _gold_service(cache, chat):
    store = GoldStandardStore()
    service = RAGService(
        store,
        QuestionVectorEmbedding(),
        chat,
        CANONICAL_PROFILE,
        semantic_cache=cache,
    )
    return service, store


def _ask_gold(service, key):
    return service.ask(CANONICAL_SCOPE, GOLD_CASES[key].question, 2)


def _assert_answer_matches_evidence(answer, expected_key):
    """Assert the answer body is derived from this request's own evidence and citations."""
    assert answer.answer_status == "answered"
    assert answer.cache_hit is False
    assert answer.answer.strip()
    assert answer.evidence
    assert answer.citations
    evidence_ids = _evidence_ids(answer)
    citation_evidence_ids = {item.evidence_id for item in answer.citations}
    claim_ids = {item.claim_id for item in answer.claims}
    assert citation_evidence_ids == evidence_ids
    assert all(item.answer_id == answer.answer_id for item in answer.citations)
    assert all(item.claim_id in claim_ids for item in answer.citations)
    assert all(expected_key in item.content for item in answer.evidence)
    assert all(item.content in answer.answer for item in answer.evidence)
    assert expected_key in answer.answer


def _ask(store, cache, *, scope, profile, k=2, mode="vector", reranker=None, chat=None,
         validation_mode="off", judge=None, question=QUESTION):
    service = RAGService(
        store,
        SyntheticEmbedding(CANONICAL_VECTOR),
        chat or SyntheticChat(),
        profile,
        retrieval_mode=mode,
        reranker=reranker,
        validation_mode=validation_mode,
        judge=judge,
        semantic_cache=cache,
    )
    return service.ask(scope, question, k)


def _ask_with(store, cache, overrides):
    store.version = overrides.get("version", CANONICAL_VERSION)
    return _ask(
        store,
        cache,
        scope=overrides.get("scope", CANONICAL_SCOPE),
        profile=overrides.get("profile", CANONICAL_PROFILE),
        k=overrides.get("k", 2),
        mode=overrides.get("mode", "vector"),
        reranker=overrides.get("reranker"),
        chat=overrides.get("chat"),
        validation_mode=overrides.get("validation_mode", "off"),
        judge=overrides.get("judge"),
    )


MATRIX_CASES = [
    ("app", {}, {"scope": Scope("app-b", "collection-a")}),
    ("collection", {}, {"scope": Scope("app-a", "collection-b")}),
    ("knowledge_version", {}, {"version": "kb-v2"}),
    ("profile", {}, {"profile": IndexProfile("parser", 200, "test", "embedding", "rev-2", "local", 2)}),
    ("retrieval_k", {"k": 2}, {"k": 3}),
    ("retrieval_mode", {"mode": "vector"}, {"mode": "hybrid"}),
    ("retrieval_reranker", {"mode": "hybrid"}, {"mode": "hybrid", "reranker": SyntheticReranker()}),
]

# 这些因素只改变检索策略/k，底层仍是同一作用域与同一索引，片段 ID 可能合法重叠。
SAME_STORE_FACTORS = {"retrieval_k", "retrieval_mode", "retrieval_reranker"}


def _run_case(baseline_overrides, variation_overrides):
    redis = MemoryRedis()
    cache = SemanticAnswerCache(redis, similarity=0.92, ttl_seconds=60, max_entries=16)
    store = SyntheticStore()
    baseline = _ask_with(store, cache, baseline_overrides)
    variation = _ask_with(store, cache, variation_overrides)
    repeat = _ask_with(store, cache, variation_overrides)
    return baseline, variation, repeat, store


def test_same_scope_same_config_hits_cache_and_preserves_answer():
    cache = SemanticAnswerCache(MemoryRedis(), similarity=0.92, ttl_seconds=60, max_entries=16)
    store = SyntheticStore()
    first = _ask_with(store, cache, {})
    second = _ask_with(store, cache, {})

    assert first.cache_hit is False
    assert second.cache_hit is True
    assert second.answer_id == first.answer_id
    assert second.answer == first.answer
    assert [item.model_dump() for item in second.citations] == [item.model_dump() for item in first.citations]
    assert [item.model_dump() for item in second.evidence] == [item.model_dump() for item in first.evidence]
    assert store.top_chunks_calls == 1


@pytest.mark.parametrize(("factor", "baseline_overrides", "variation_overrides"), MATRIX_CASES,
                         ids=[case[0] for case in MATRIX_CASES])
def test_single_factor_isolation_matrix(factor, baseline_overrides, variation_overrides):
    baseline, variation, repeat, store = _run_case(baseline_overrides, variation_overrides)
    variation_scope = variation_overrides.get("scope", CANONICAL_SCOPE)
    variation_profile = variation_overrides.get("profile", CANONICAL_PROFILE)
    variation_version = variation_overrides.get("version", CANONICAL_VERSION)
    expected_key = f"{variation_scope.id}|{variation_profile.id[:12]}|{variation_version}"
    baseline_evidence_ids = _evidence_ids(baseline)
    variation_evidence_ids = _evidence_ids(variation)

    assert baseline.cache_hit is False
    assert baseline.answer_status == "answered"
    assert variation.cache_hit is False
    assert variation.answer_status == "answered"
    assert variation.answer_id != baseline.answer_id
    assert variation.answer != baseline.answer
    assert _citation_ids(variation).isdisjoint(_citation_ids(baseline))
    assert all(item.scope_id == variation_scope.id for item in variation.evidence)
    # 新答案正文须由本次新检索证据生成，引用非空且恰好指向本次证据。
    _assert_answer_matches_evidence(variation, expected_key)

    # 整份缓存复用会原样回放基准答案与证据，这里显式排除。同库不同 k/mode/reranker
    # 允许合法片段重叠（共享 chunk_id），因此对它们只要求证据集合确有变化、答案正文为新生成；
    # 其余命名空间因素（app/collection/版本/profile）证据必须完全不相交。
    assert variation_evidence_ids != baseline_evidence_ids
    if factor in SAME_STORE_FACTORS:
        if factor == "retrieval_k":
            # 同库 k=2 -> k=3：基准证据是变化后证据的真子集，属合法重叠而非整份复用。
            assert baseline_evidence_ids < variation_evidence_ids
            assert len(baseline.evidence) == 2
            assert len(variation.evidence) == 3
    else:
        assert variation_evidence_ids.isdisjoint(baseline_evidence_ids)

    # 重复查询命中缓存时保留新正文、新引用与新证据，而非回退到基准内容。
    assert repeat.cache_hit is True
    assert repeat.answer_id == variation.answer_id
    assert repeat.answer == variation.answer
    assert [item.model_dump() for item in repeat.citations] == [
        item.model_dump() for item in variation.citations]
    assert [item.model_dump() for item in repeat.evidence] == [
        item.model_dump() for item in variation.evidence]
    assert store.top_chunks_calls + store.snapshot_calls == 2


def test_similarity_threshold_boundary_uses_inclusive_comparison():
    cache = SemanticAnswerCache(MemoryRedis(), similarity=0.92, ttl_seconds=60, max_entries=16)
    answer = _answer("边界答案。")
    cache.store("app-a:collection-a", "profile", CANONICAL_VERSION, "问题", CANONICAL_VECTOR, answer)

    at_boundary = cache.lookup("app-a:collection-a", "profile", CANONICAL_VERSION, _unit(0.92))
    above = cache.lookup("app-a:collection-a", "profile", CANONICAL_VERSION, _unit(0.9201))
    below = cache.lookup("app-a:collection-a", "profile", CANONICAL_VERSION, _unit(0.9199))
    far_below = cache.lookup("app-a:collection-a", "profile", CANONICAL_VERSION, _unit(0.5))

    assert at_boundary is not None
    assert at_boundary.answer_id == answer.answer_id
    assert above is not None
    assert above.answer_id == answer.answer_id
    assert below is None
    assert far_below is None


def test_similarity_threshold_is_configurable():
    cache = SemanticAnswerCache(MemoryRedis(), similarity=0.8, ttl_seconds=60, max_entries=16)
    answer = _answer("可配置阈值答案。")
    cache.store("app-a:collection-a", "profile", CANONICAL_VERSION, "问题", CANONICAL_VECTOR, answer)

    assert cache.lookup("app-a:collection-a", "profile", CANONICAL_VERSION, _unit(0.8)) is not None
    assert cache.lookup("app-a:collection-a", "profile", CANONICAL_VERSION, _unit(0.7999)) is None


def test_controlled_false_hit_false_miss_and_out_of_scope_reuse_counts():
    false_hits = 0
    false_misses = 0
    out_of_scope_reuses = 0

    # 金标预期独立于被测返回：反义问法与规范问法预期互斥，同义改写与规范问法预期一致。
    assert GOLD_CASES["antonym"].expected != GOLD_CASES["canonical"].expected
    assert GOLD_CASES["synonym"].expected == GOLD_CASES["canonical"].expected

    # 冷缓存：两问法各自在空缓存下走完整 RAGService.ask，先核各自正确答案。
    for key in ("antonym", "synonym"):
        cold_chat = GoldStandardChat()
        cold_service, cold_store = _gold_service(
            SemanticAnswerCache(MemoryRedis(), similarity=0.92, ttl_seconds=60, max_entries=16),
            cold_chat,
        )
        cold = _ask_gold(cold_service, key)
        assert cold.cache_hit is False
        assert cold.answer == GOLD_CASES[key].expected
        assert cold_chat.calls == 1
        assert cold_store.top_chunks_calls == 1

    # 预热：以规范问法写入语义缓存，确认命中路径跳过检索与生成。
    cache = SemanticAnswerCache(MemoryRedis(), similarity=0.92, ttl_seconds=60, max_entries=16)
    chat = GoldStandardChat()
    service, store = _gold_service(cache, chat)
    canonical = _ask_gold(service, "canonical")
    assert canonical.cache_hit is False
    assert canonical.answer == GOLD_CASES["canonical"].expected
    assert chat.calls == 1
    assert store.top_chunks_calls == 1

    # 反义问法：固定向量余弦 0.98 >= 0.92，命中并返回旧答案，违背其互斥预期 -> 误命中。
    antonym = _ask_gold(service, "antonym")
    if antonym.cache_hit and antonym.answer != GOLD_CASES["antonym"].expected:
        false_hits += 1
    assert antonym.cache_hit is True
    assert antonym.answer_id == canonical.answer_id
    assert antonym.answer == GOLD_CASES["canonical"].expected
    assert antonym.answer != GOLD_CASES["antonym"].expected
    assert chat.calls == 1
    assert store.top_chunks_calls == 1

    # 同义问法：固定向量余弦 0.90 < 0.92，未命中后重生成且答案正确 -> 漏命中（阴性结果）。
    synonym = _ask_gold(service, "synonym")
    if synonym.cache_hit is False and synonym.answer == GOLD_CASES["synonym"].expected:
        false_misses += 1
    assert synonym.cache_hit is False
    assert synonym.answer_id != canonical.answer_id
    assert synonym.answer == GOLD_CASES["synonym"].expected
    assert chat.calls == 2
    assert store.top_chunks_calls == 2

    # 越界复用：直接命名空间维度 + 服务层单因素矩阵，均不得复用旧答案/越界证据。
    direct = SemanticAnswerCache(MemoryRedis(), similarity=0.92, ttl_seconds=60, max_entries=16)
    direct.store("app-a:collection-a", "profile", CANONICAL_VERSION,
                 GOLD_CASES["canonical"].question, list(GOLD_CASES["canonical"].vector),
                 _answer(GOLD_CASES["canonical"].expected))

    for namespace in (
        ("app-b:collection-a", "profile", CANONICAL_VERSION),
        ("app-a:collection-b", "profile", CANONICAL_VERSION),
        ("app-a:collection-a", "profile", "kb-v2"),
        ("app-a:collection-a", "other-profile", CANONICAL_VERSION),
        ("app-a:collection-a", "profile:chat-v2", CANONICAL_VERSION),
    ):
        if direct.lookup(*namespace, list(GOLD_CASES["canonical"].vector)) is not None:
            out_of_scope_reuses += 1

    for _factor, baseline_overrides, variation_overrides in MATRIX_CASES:
        baseline, variation, _repeat, _store = _run_case(baseline_overrides, variation_overrides)
        variation_scope = variation_overrides.get("scope", CANONICAL_SCOPE)
        if (variation.cache_hit
                or variation.answer_id == baseline.answer_id
                or variation.answer == baseline.answer
                or any(item.scope_id != variation_scope.id for item in variation.evidence)):
            out_of_scope_reuses += 1

    assert false_hits == 1
    assert false_misses == 1
    assert out_of_scope_reuses == 0


def test_cache_namespace_separates_chat_version_and_validation_mode():
    cache = SemanticAnswerCache(MemoryRedis(), similarity=0.92, ttl_seconds=60, max_entries=16)
    store = SyntheticStore()

    chat_v1 = _ask_with(store, cache, {"chat": SyntheticChat("chat-v1")})
    chat_v2 = _ask_with(store, cache, {"chat": SyntheticChat("chat-v2")})
    assert chat_v1.cache_hit is False
    assert chat_v2.cache_hit is False
    assert chat_v2.answer_id != chat_v1.answer_id
    assert "chat-v2" in chat_v2.answer
    assert "chat-v1" not in chat_v2.answer

    off = _ask_with(store, cache, {"validation_mode": "off"})
    annotated = _ask_with(store, cache, {"validation_mode": "annotate", "judge": SyntheticJudge()})
    assert off.cache_hit is False
    assert annotated.cache_hit is False
    assert annotated.answer_id != off.answer_id
    assert off.verification is None
    assert annotated.verification is not None
    assert all(item.support_status == "supported" for item in annotated.citations)
