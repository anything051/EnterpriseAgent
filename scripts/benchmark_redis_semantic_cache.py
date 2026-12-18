"""Measure semantic cache hit rate and Redis lookup latency with configured embeddings."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import platform
from time import perf_counter, sleep
from uuid import uuid4

from redis import Redis

from enterprise_rag.adapters.models import create_models
from enterprise_rag.adapters.redis_features import FixedWindowRateLimiter, SemanticAnswerCache
from enterprise_rag.config import Settings
from enterprise_rag.core.citations import Answer
from enterprise_rag.core.embeddings import validate_vectors


PAIRS = [
    ("页表保存什么映射？", "页表记录虚拟页和物理页框之间的对应关系。"),
    ("TLB 的作用是什么？", "地址转换后备缓冲区用来加速页表查询。"),
    ("进程和线程有什么区别？", "线程共享进程资源，而进程拥有独立地址空间。"),
    ("死锁产生需要哪些条件？", "互斥、占有并等待、不可抢占和循环等待会共同导致死锁。"),
    ("什么是虚拟内存？", "虚拟内存让进程看到比实际物理内存更大的地址空间。"),
    ("LRU 页面置换怎么选择页面？", "LRU 淘汰最长时间没有被访问的页面。"),
    ("TCP 三次握手的目的是什么？", "TCP 通过三次报文交换建立双方连接状态。"),
    ("HTTP 和 HTTPS 的主要差异？", "HTTPS 在 HTTP 传输上增加 TLS 加密与身份校验。"),
    ("数据库事务的 ACID 包含什么？", "ACID 指原子性、一致性、隔离性和持久性。"),
    ("索引为什么能加快数据库查询？", "索引通过额外的数据结构减少需要扫描的记录。"),
    ("Redis 适合存放哪类数据？", "Redis 常用于低延迟访问的缓存和短期状态数据。"),
    ("消息队列有什么用途？", "消息队列可以解耦生产者与消费者并缓冲流量。"),
    ("微服务之间如何发现彼此？", "服务发现机制维护服务实例地址并提供查询。"),
    ("什么是幂等接口？", "幂等操作重复执行多次仍产生同样的最终效果。"),
    ("容器和虚拟机的区别？", "容器共享宿主机内核，虚拟机运行独立客户机系统。"),
    ("负载均衡器的作用是什么？", "负载均衡把请求分配到多个服务实例。"),
    ("什么是最小权限原则？", "最小权限要求主体只获得完成工作所需的权限。"),
    ("API 限流为什么重要？", "限流能限制突发请求并保护服务容量。"),
    ("向量检索如何比较文本？", "向量检索根据文本嵌入之间的距离或相似度排序。"),
    ("RAG 如何减少无依据回答？", "RAG 先检索相关资料，再要求生成模型依据资料回答。"),
]


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    return round(ordered[min(len(ordered) - 1, int((len(ordered) - 1) * fraction))], 3)


def latency_summary(values: list[float]) -> dict[str, float]:
    return {"p50": percentile(values, 0.50), "p95": percentile(values, 0.95)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    settings = Settings()
    embedding, _chat = create_models(settings)
    redis_client = Redis.from_url(settings.redis_url.get_secret_value(), decode_responses=True,
                                  socket_connect_timeout=1, socket_timeout=2)
    try:
        redis_client.ping()
        redis_info = redis_client.info("server")
        cache = SemanticAnswerCache(redis_client, similarity=settings.semantic_cache_similarity,
                                    ttl_seconds=settings.semantic_cache_ttl_seconds,
                                    max_entries=settings.semantic_cache_max_entries)
        vectors = [validate_vectors([embedding.embed_query(question)], 1, settings.embedding_dimension)[0]
                   for pair in PAIRS for question in pair]
        run_id = uuid4().hex
        scope_id = f"redis-cache-benchmark:{run_id}"
        profile_id = settings.index_profile().id
        version = "fixed-question-pair-set-v1"
        for index, (question, _paraphrase) in enumerate(PAIRS):
            cache.store(scope_id, profile_id, version, question, vectors[index * 2],
                        Answer(answer_id=uuid4(), answer_status="answered", answer=f"benchmark-case-{index}"))

        hit_ms, miss_ms, semantic_lookup_ms = [], [], []
        correct_hits = 0
        for index, (question, paraphrase) in enumerate(PAIRS):
            exact_vector = vectors[index * 2]
            semantic_vector = vectors[index * 2 + 1]

            started = perf_counter()
            exact_hit = cache.lookup(scope_id, profile_id, version, exact_vector)
            hit_ms.append((perf_counter() - started) * 1000)
            if exact_hit is None or exact_hit.answer != f"benchmark-case-{index}":
                raise RuntimeError(f"Expected an exact cache hit for case {index}: {question}")

            started = perf_counter()
            semantic_hit = cache.lookup(scope_id, profile_id, version, semantic_vector)
            semantic_lookup_ms.append((perf_counter() - started) * 1000)
            correct_hits += int(semantic_hit is not None and semantic_hit.answer == f"benchmark-case-{index}")

            started = perf_counter()
            miss = cache.lookup(scope_id, profile_id, f"{version}:empty", semantic_vector)
            miss_ms.append((perf_counter() - started) * 1000)
            if miss is not None:
                raise RuntimeError(f"Expected an empty namespace miss for case {index}: {paraphrase}")

        limiter = FixedWindowRateLimiter(redis_client, requests=3, window_seconds=2)
        limiter_identity = f"benchmark:{run_id}:principal"
        rate_limit_attempts = []
        for attempt in range(4):
            allowed, remaining, ttl = limiter.check(limiter_identity)
            rate_limit_attempts.append({
                "attempt": attempt + 1,
                "allowed": allowed,
                "remaining": remaining,
                "retry_after_seconds": ttl,
            })
        blocked_attempts = [item for item in rate_limit_attempts if not item["allowed"]]
        if len(blocked_attempts) != 1:
            raise RuntimeError(f"Expected one blocked rate-limit attempt: {rate_limit_attempts}")
        recovery_wait_seconds = blocked_attempts[0]["retry_after_seconds"] + 0.2
        sleep(recovery_wait_seconds)
        recovered_allowed, recovered_remaining, recovered_ttl = limiter.check(limiter_identity)

        result = {
            "created_at": datetime.now(timezone.utc).isoformat(),
            "runtime": {"python": platform.python_version(), "redis": redis_info.get("redis_version")},
            "embedding": {"provider": settings.embedding_provider, "model": settings.embedding_model,
                          "revision": settings.embedding_revision, "dimension": settings.embedding_dimension},
            "cache": {"similarity_threshold": settings.semantic_cache_similarity,
                      "max_entries": settings.semantic_cache_max_entries,
                      "ttl_seconds": settings.semantic_cache_ttl_seconds},
            "case_count": len(PAIRS),
            "exact_hit_count": len(PAIRS),
            "correct_semantic_hits": correct_hits,
            "hit_rate": round(correct_hits / len(PAIRS), 4),
            "redis_lookup_hit_ms": latency_summary(hit_ms),
            "redis_lookup_miss_ms": latency_summary(miss_ms),
            "redis_lookup_semantic_attempt_ms": latency_summary(semantic_lookup_ms),
            "rate_limit": {
                "requests": limiter.requests,
                "window_seconds": limiter.window_seconds,
                "attempts": rate_limit_attempts,
                "allowed_count": sum(item["allowed"] for item in rate_limit_attempts),
                "blocked_count": len(blocked_attempts),
                "recovery_wait_seconds": recovery_wait_seconds,
                "recovered_after_window": recovered_allowed,
                "recovered_remaining": recovered_remaining,
                "recovered_retry_after_seconds": recovered_ttl,
            },
            "latency_scope": "Redis cache lookup only; excludes embedding, retrieval, and answer generation. Exact-hit and empty-namespace miss latencies are measured separately from semantic attempts.",
            "answer_payload": "synthetic labels used only to identify the matched question; no answer quality is measured",
        }
        output = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
        print(output, end="")
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(output, encoding="utf-8")
    finally:
        redis_client.close()


if __name__ == "__main__":
    main()
