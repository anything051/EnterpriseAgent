"""Redis backed semantic answer cache and fixed-window question limiter."""

from hashlib import sha256
import json
import re
import time
from typing import Any

from enterprise_rag.core.citations import Answer


def _digest(value: str) -> str:
    return sha256(value.encode("utf-8")).hexdigest()


def _question_key(question: str) -> str:
    normalized = re.sub(r"\s+", " ", question).strip().casefold()
    return _digest(normalized)


class SemanticAnswerCache:
    def __init__(self, client: Any, *, similarity: float = 0.92, ttl_seconds: int = 3600,
                 max_entries: int = 256):
        self.client = client
        self.similarity = similarity
        self.ttl_seconds = ttl_seconds
        self.max_entries = max_entries

    @staticmethod
    def _prefix(scope_id: str, profile_id: str, knowledge_version: str) -> str:
        identity = json.dumps([scope_id, profile_id, knowledge_version], separators=(",", ":"))
        return f"rag:semantic:v1:{_digest(identity)}:"

    def lookup(self, scope_id: str, profile_id: str, knowledge_version: str,
               vector: list[float]) -> Answer | None:
        prefix = self._prefix(scope_id, profile_id, knowledge_version)
        index_key = prefix + "index"
        keys = self.client.zrange(index_key, -self.max_entries, -1)
        if not keys:
            return None
        payloads = self.client.mget(keys)
        dead_keys = []
        best_answer = None
        best_score = self.similarity
        for key, payload in zip(keys, payloads, strict=True):
            if payload is None:
                dead_keys.append(key)
                continue
            try:
                item = json.loads(payload)
                cached_vector = item["vector"]
                if len(cached_vector) != len(vector):
                    continue
                score = sum(left * right for left, right in zip(vector, cached_vector, strict=True))
                if score >= best_score:
                    best_score = score
                    best_answer = Answer.model_validate(item["answer"])
            except (KeyError, TypeError, ValueError, json.JSONDecodeError):
                dead_keys.append(key)
        if dead_keys:
            self.client.zrem(index_key, *dead_keys)
        return best_answer

    def store(self, scope_id: str, profile_id: str, knowledge_version: str, question: str,
              vector: list[float], answer: Answer) -> None:
        prefix = self._prefix(scope_id, profile_id, knowledge_version)
        index_key = prefix + "index"
        entry_key = prefix + _question_key(question)
        payload = json.dumps({
            "vector": vector,
            "answer": answer.model_copy(update={"cache_hit": False}).model_dump(mode="json"),
        }, ensure_ascii=False, separators=(",", ":"))
        self.client.set(entry_key, payload, ex=self.ttl_seconds)
        self.client.zadd(index_key, {entry_key: time.time()})
        excess = self.client.zcard(index_key) - self.max_entries
        if excess > 0:
            evicted = self.client.zrange(index_key, 0, excess - 1)
            self.client.zremrangebyrank(index_key, 0, excess - 1)
            if evicted:
                self.client.delete(*evicted)
        self.client.expire(index_key, self.ttl_seconds)


_FIXED_WINDOW_SCRIPT = """
local count = redis.call('INCR', KEYS[1])
if count == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end
return {count, redis.call('TTL', KEYS[1])}
"""


class FixedWindowRateLimiter:
    def __init__(self, client: Any, *, requests: int = 60, window_seconds: int = 60):
        self.client = client
        self.requests = requests
        self.window_seconds = window_seconds

    def check(self, identity: str, *, now: float | None = None) -> tuple[bool, int, int]:
        current = time.time() if now is None else now
        bucket = int(current // self.window_seconds)
        key = f"rag:ratelimit:v1:{_digest(identity)}:{bucket}"
        count, ttl = self.client.eval(_FIXED_WINDOW_SCRIPT, 1, key, self.window_seconds + 1)
        count, ttl = int(count), max(1, int(ttl))
        return count <= self.requests, max(0, self.requests - count), ttl


def enforce_request_limit(limiter: FixedWindowRateLimiter, principal: str, client_ip: str) -> tuple[bool, int]:
    principal_allowed, _remaining, principal_ttl = limiter.check(f"principal:{principal}")
    ip_allowed, _remaining, ip_ttl = limiter.check(f"ip:{client_ip}")
    return principal_allowed and ip_allowed, max(principal_ttl, ip_ttl)
