"""Reproducible concurrency load test for the traced question-answering path.

The real mode uses the configured local Ollama chat/embedding models and
PostgreSQL. The synthetic mode intentionally replaces only the model adapters
with deterministic fixtures so API/retrieval/storage overhead can be isolated;
it must not be reported as model inference capability.
"""

import argparse
import asyncio
from collections import Counter
from datetime import datetime, timezone
from hashlib import sha256
import json
import math
import os
from pathlib import Path
from time import perf_counter
from uuid import uuid4

import httpx

from enterprise_rag.adapters.models import create_models
from enterprise_rag.adapters.postgres import PostgresStore
from enterprise_rag.api.main import create_app
from enterprise_rag.config import Settings
from enterprise_rag.core.documents import Scope
from enterprise_rag.core.embeddings import IndexProfile
from enterprise_rag.core.generation import Draft, DraftClaim, GeneratedDraft
from enterprise_rag.core.observability import FileTraceStore
from enterprise_rag.core.service import RAGService

QUESTION = "LRU 页面置换算法优先淘汰哪个页面？"
DOCUMENT = "# 页面置换\n\nLRU 页面置换算法优先淘汰最长时间未被使用的页面。\n"
ANSWER = "LRU 页面置换算法优先淘汰最长时间未被使用的页面。"


class SyntheticEmbedding:
    def embed_documents(self, texts):
        return [self.embed_query(text) for text in texts]

    def embed_query(self, _text):
        return [1.0, 0.0]


class SyntheticChat:
    def generate(self, _question, candidates):
        return GeneratedDraft(
            Draft(claims=[DraftClaim(text=ANSWER, evidence_ids=[candidates[0].evidence_id])]),
            input_tokens=None,
            output_tokens=None,
        )


def percentile(values: list[float], percent: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    position = (len(ordered) - 1) * percent / 100
    lower, upper = math.floor(position), math.ceil(position)
    if lower == upper:
        return ordered[lower]
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


def summary(values: list[float]) -> dict:
    return {
        "count": len(values),
        "p50_ms": None if not values else round(percentile(values, 50), 2),
        "p95_ms": None if not values else round(percentile(values, 95), 2),
        "max_ms": None if not values else round(max(values), 2),
        "mean_ms": None if not values else round(sum(values) / len(values), 2),
    }


def ollama_digest(base_url: str, model: str) -> str:
    with httpx.Client(trust_env=False, timeout=10) as client:
        response = client.get(f"{base_url.rstrip('/')}/api/tags")
        response.raise_for_status()
        models = response.json().get("models", [])
    for item in models:
        if item.get("name") == model or item.get("model") == model:
            digest = item.get("digest")
            if isinstance(digest, str) and len(digest.removeprefix("sha256:")) == 64:
                return digest.removeprefix("sha256:")
    raise RuntimeError(f"Ollama model not found: {model}")


def build_service(args, settings: Settings, trace_store: FileTraceStore) -> RAGService:
    store = PostgresStore(settings.database_url.get_secret_value())
    if args.mode == "synthetic":
        profile = IndexProfile(
            "loadtest-fixture", settings.chunk_chars, "synthetic", "synthetic-embedding",
            "b" * 64, "synthetic://fixture", 2,
        )
        return RAGService(
            store, SyntheticEmbedding(), SyntheticChat(), profile,
            retrieval_mode="hybrid", validation_mode="off", trace_store=trace_store,
        )
    embedding, chat = create_models(settings)
    return RAGService(
        store, embedding, chat, settings.index_profile(),
        retrieval_mode=settings.retrieval_mode, reranker=None,
        validation_mode=settings.validation_mode, judge=chat, trace_store=trace_store,
    )


async def run_level(client: httpx.AsyncClient, headers: dict, concurrency: int, count: int) -> list[dict]:
    semaphore = asyncio.Semaphore(concurrency)

    async def one(index: int) -> dict:
        async with semaphore:
            started = perf_counter()
            status = None
            body = {}
            error_type = None
            try:
                response = await client.post(
                    "/questions", headers=headers,
                    json={"collection_id": "load", "question": QUESTION, "k": 3},
                )
                status = response.status_code
                try:
                    body = response.json()
                except ValueError:
                    body = {}
            except Exception as error:  # keep the load-test result, never a secret-bearing message
                error_type = type(error).__name__
            return {
                "index": index,
                "status_code": status,
                "answer_status": body.get("answer_status") if isinstance(body, dict) else None,
                "trace_id": body.get("trace_id") if isinstance(body, dict) else None,
                "error_code": (body.get("error") or {}).get("code") if isinstance(body, dict) else None,
                "error_type": error_type,
                "elapsed_ms": round((perf_counter() - started) * 1000, 2),
            }

    return list(await asyncio.gather(*(one(index) for index in range(count))))


def level_result(level: int, records: list[dict], wall_ms: float, traces: list) -> dict:
    latencies = [item["elapsed_ms"] for item in records]
    successes = [item for item in records if item["status_code"] == 200 and item["answer_status"] == "answered"]
    errors = [item for item in records if item["status_code"] != 200 or item["error_type"] is not None]
    refusals = [item for item in records if item["status_code"] == 200
                and item["answer_status"] == "insufficient_evidence"]
    stage_attributes = ("retrieval_ms", "embedding_ms", "vector_search_ms", "lexical_search_ms",
                        "fusion_ms", "rerank_ms", "generation_ms", "validation_ms", "total_ms")
    stage_values = {
        name: [getattr(trace.timings, name) for trace in traces if trace is not None]
        for name in stage_attributes
    }
    return {
        "concurrency": level,
        "requests": len(records),
        "wall_ms": round(wall_ms, 2),
        "throughput_rps": round(len(records) / (wall_ms / 1000), 3) if wall_ms else None,
        "success_throughput_rps": round(len(successes) / (wall_ms / 1000), 3) if wall_ms else None,
        "error_count": len(errors),
        "error_rate": round(len(errors) / len(records), 4) if records else None,
        "refusal_count": len(refusals),
        "refusal_rate": round(len(refusals) / len(records), 4) if records else None,
        "latency_ms": summary(latencies),
        "success_latency_ms": summary([item["elapsed_ms"] for item in successes]),
        "answer_statuses": dict(Counter(item["answer_status"] or "error" for item in records)),
        "trace_count": sum(trace is not None for trace in traces),
        "stage_ms": {name: summary(values) for name, values in stage_values.items()},
    }


async def measure(args, app, trace_store: FileTraceStore) -> dict:
    levels = [int(value.strip()) for value in args.concurrency.split(",") if value.strip()]
    if not levels or any(level < 1 for level in levels):
        raise ValueError("concurrency levels must be positive integers")
    headers = {"Authorization": f"Bearer {args.token}"}
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://loadtest", timeout=args.timeout) as client:
        warmup = await client.post(
            "/questions", headers=headers,
            json={"collection_id": "load", "question": QUESTION, "k": 3},
        )
        warmup_body = warmup.json() if warmup.headers.get("content-type", "").startswith("application/json") else {}
        if not isinstance(warmup_body, dict):
            warmup_body = {}
        warmup_trace_id = warmup_body.get("trace_id")
        warmup_lookup = (await client.get(f"/traces/{warmup_trace_id}", headers=headers)).status_code \
            if warmup_trace_id else None
        results = []
        for level in levels:
            started = perf_counter()
            records = await run_level(client, headers, level, args.requests)
            wall_ms = (perf_counter() - started) * 1000
            traces = [trace_store.get(item["trace_id"]) if item.get("trace_id") else None for item in records]
            trace_id = next((item["trace_id"] for item in records if item.get("trace_id")), None)
            lookup_status = None
            if trace_id:
                lookup_status = (await client.get(f"/traces/{trace_id}", headers=headers)).status_code
            result = level_result(level, records, wall_ms, traces)
            result["trace_lookup_status"] = lookup_status
            results.append(result)
            print(
                f"concurrency={level} requests={len(records)} throughput={result['throughput_rps']} rps "
                f"p50={result['latency_ms']['p50_ms']}ms p95={result['latency_ms']['p95_ms']}ms "
                f"error_rate={result['error_rate']} trace_count={result['trace_count']}"
            )
        return {
            "warmup_status_code": warmup.status_code,
            "warmup_trace_lookup_status": warmup_lookup,
            "levels": results,
        }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dsn", default=os.environ.get("RAG_TEST_DATABASE_URL", ""))
    parser.add_argument("--mode", choices=("real", "synthetic"), default="real")
    parser.add_argument("--concurrency", default="1,5,10,20")
    parser.add_argument("--requests", type=int, default=20)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--trace-dir", type=Path, default=Path("runs/036-loadtest/traces"))
    parser.add_argument("--app-id", default=f"loadtest-036-{uuid4().hex[:8]}")
    parser.add_argument("--ollama-url", default="http://127.0.0.1:11434")
    parser.add_argument("--chat-model", default="qwen3.5:9b")
    parser.add_argument("--embedding-model", default="nomic-embed-text:latest")
    parser.add_argument("--embedding-dimension", type=int, default=768)
    parser.add_argument("--embedding-revision", default="")
    parser.add_argument("--validation-mode", choices=("off", "annotate", "gate"), default="off")
    parser.add_argument("--timeout", type=float, default=180.0)
    args = parser.parse_args()
    if not args.dsn:
        parser.error("--dsn or RAG_TEST_DATABASE_URL is required")
    if args.requests < 1:
        parser.error("--requests must be positive")
    if args.mode == "synthetic" and args.validation_mode != "off":
        parser.error("synthetic mode only supports --validation-mode off")

    args.token = "loadtest-036-" + uuid4().hex
    if args.mode == "real":
        revision = args.embedding_revision or ollama_digest(args.ollama_url, args.embedding_model)
        settings = Settings(
            _env_file=None,
            database_url=args.dsn,
            app_id=args.app_id,
            collection_tokens={"load": args.token},
            chat_provider="ollama",
            chat_model=args.chat_model,
            chat_timeout=args.timeout,
            embedding_provider="ollama",
            embedding_model=args.embedding_model,
            embedding_revision=revision,
            embedding_dimension=args.embedding_dimension,
            embedding_timeout=min(args.timeout, 30),
            retrieval_mode="hybrid",
            validation_mode=args.validation_mode,
            reranker_dir=None,
            trace_dir=args.trace_dir,
        )
    else:
        settings = Settings(
            _env_file=None,
            database_url=args.dsn,
            app_id=args.app_id,
            collection_tokens={"load": args.token},
            chat_provider="ollama",
            chat_model="synthetic-fixture",
            embedding_provider="ollama",
            embedding_model="synthetic-fixture",
            embedding_revision="b" * 64,
            embedding_dimension=2,
            retrieval_mode="hybrid",
            validation_mode="off",
            reranker_dir=None,
            trace_dir=args.trace_dir,
        )

    trace_store = FileTraceStore(args.trace_dir)
    service = build_service(args, settings, trace_store)
    scope = Scope(settings.app_id, "load")
    service.ingest(scope, "loadtest.md", DOCUMENT.encode("utf-8"))
    app = create_app(settings, service)

    started_at = datetime.now(timezone.utc)
    measured = asyncio.run(measure(args, app, trace_store))
    output = {
        "schema_version": 1,
        "card": "036-observability-loadtest",
        "mode": args.mode,
        "started_at": started_at.isoformat(),
        "finished_at": datetime.now(timezone.utc).isoformat(),
        "app_id": settings.app_id,
        "requests_per_level": args.requests,
        "concurrency_levels": [item["concurrency"] for item in measured["levels"]],
        "retrieval_mode": settings.retrieval_mode,
        "validation_mode": settings.validation_mode,
        "reranker": "disabled (RAG_RERANKER_DIR not configured)",
        "chat_model": settings.chat_model,
        "embedding_model": settings.embedding_model,
        "embedding_dimension": settings.embedding_dimension,
        "document_sha256": sha256(DOCUMENT.encode("utf-8")).hexdigest(),
        "question": QUESTION,
        "warmup_status_code": measured["warmup_status_code"],
        "warmup_trace_lookup_status": measured["warmup_trace_lookup_status"],
        "levels": measured["levels"],
    }
    output_path = args.output or Path(
        f"docs/enterprise/036-observability-loadtest-results/{args.mode}-{started_at:%Y%m%dT%H%M%SZ}.json"
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {output_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
