"""Read-only local readiness checks for PostgreSQL, Ollama, embeddings, and BGE."""

from __future__ import annotations

from hashlib import file_digest
import math
import os
from pathlib import Path
import sys
from urllib.request import Request, urlopen
import json


ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
sys.path.insert(0, str(ROOT / "src"))

from enterprise_rag.adapters.reranker import ARTIFACTS, OnnxReranker  # noqa: E402
from enterprise_rag.config import Settings  # noqa: E402


def _request_json(url: str, payload: dict | None = None) -> dict:
    data = None if payload is None else json.dumps(payload).encode()
    request = Request(url, data=data, headers={"Content-Type": "application/json"})
    with urlopen(request, timeout=30) as response:
        result = json.load(response)
    if not isinstance(result, dict):
        raise ValueError("Ollama returned a non-object response")
    return result


def _model_tag(name: str) -> str:
    tail = name.rsplit("/", 1)[-1]
    return name if ":" in tail else f"{name}:latest"


def _report(label: str, passed: bool, detail: str) -> bool:
    status = "PASS" if passed else "FAIL"
    print(f"[{status}] {label}: {detail}")
    return passed


def main() -> int:
    try:
        settings = Settings()
    except Exception as error:
        print(f"[FAIL] configuration: {type(error).__name__}; .env/settings are invalid or incomplete")
        return 1

    passed: list[bool] = []
    database_name = "unknown"
    try:
        import psycopg

        with psycopg.connect(settings.database_url.get_secret_value(), connect_timeout=5) as connection:
            with connection.cursor() as cursor:
                cursor.execute("SELECT current_database(), EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'vector')")
                database_name, vector_installed = cursor.fetchone()
        passed.append(_report("PostgreSQL connection", database_name == "course_rag",
                              f"connected database={database_name}; expected course_rag"))
        passed.append(_report("pgvector extension", vector_installed is True,
                              "installed" if vector_installed else "vector extension is absent"))
    except Exception as error:
        passed.extend((False, False))
        print(f"[FAIL] PostgreSQL connection: {type(error).__name__}; check the local DSN and server")
        print("[FAIL] pgvector extension: not checked because the database connection failed")

    ollama_url = str(settings.ollama_base_url).rstrip("/")
    try:
        tags = _request_json(f"{ollama_url}/api/tags").get("models", [])
        model_rows = [row for row in tags if isinstance(row, dict)] if isinstance(tags, list) else []
        by_name = {row.get("name"): row for row in model_rows}
    except Exception as error:
        by_name = {}
        print(f"[FAIL] Ollama model list: {type(error).__name__}; check the configured local endpoint")

    chat_tag = _model_tag(settings.chat_model)
    embedding_tag = _model_tag(settings.embedding_model)
    try:
        chat_present = settings.chat_provider == "ollama" and chat_tag in by_name
        if chat_present:
            _request_json(f"{ollama_url}/api/show", {"name": settings.chat_model})
            chat_probe = _request_json(f"{ollama_url}/api/generate", {
                "model": settings.chat_model,
                "prompt": "Reply with OK.",
                "stream": False,
                "think": False,
                "options": {"num_predict": 8},
            })
            chat_ready = isinstance(chat_probe.get("response"), str) and bool(chat_probe["response"].strip())
        else:
            chat_ready = False
        passed.append(_report("Ollama chat model", chat_ready,
                              f"{chat_tag}; local generation probe succeeded" if chat_ready
                              else f"missing, unavailable, or generation probe failed ({chat_tag})"))
    except Exception as error:
        passed.append(False)
        print(f"[FAIL] Ollama chat model: {type(error).__name__}; check the configured local endpoint")

    try:
        embedding_present = settings.embedding_provider == "ollama" and embedding_tag in by_name
        if embedding_present:
            _request_json(f"{ollama_url}/api/show", {"name": settings.embedding_model})
        actual_revision = by_name.get(embedding_tag, {}).get("digest", "").removeprefix("sha256:")
        revision_matches = (embedding_present and actual_revision == settings.embedding_revision)
        passed.append(_report("Ollama embedding model and digest", revision_matches,
                              f"{embedding_tag}; digest {'matches' if revision_matches else 'missing or mismatched'}"))
    except Exception as error:
        passed.append(False)
        print(f"[FAIL] Ollama embedding model and digest: {type(error).__name__}")

    try:
        response = _request_json(f"{ollama_url}/api/embed", {
            "model": settings.embedding_model,
            "input": ["RAG embedding dimension readiness probe"],
            "truncate": False,
        })
        vectors = response.get("embeddings")
        vector = vectors[0] if isinstance(vectors, list) and len(vectors) == 1 else None
        dimension_ok = (settings.embedding_dimension == 1024 and isinstance(vector, list)
                        and len(vector) == 1024
                        and all(isinstance(value, (int, float)) and math.isfinite(value) for value in vector))
        passed.append(_report("1024-dimensional embedding probe", dimension_ok,
                              f"configured={settings.embedding_dimension}; returned="
                              f"{len(vector) if isinstance(vector, list) else 'no vector'}"))
    except Exception as error:
        passed.append(False)
        print(f"[FAIL] 1024-dimensional embedding probe: {type(error).__name__}")

    try:
        directory = settings.reranker_dir
        if directory is None:
            raise FileNotFoundError("RAG_RERANKER_DIR is unset")
        for filename, expected in ARTIFACTS.items():
            path = directory / filename
            with path.open("rb") as stream:
                actual = file_digest(stream, "sha256").hexdigest()
            if actual != expected:
                raise ValueError(f"checksum mismatch: {filename}")
        reranker = OnnxReranker(directory, timeout=settings.reranker_timeout)
        try:
            scores = reranker.score("RAG readiness", ["This is a local reranker readiness probe."])
        finally:
            reranker.close()
        reranker_ok = len(scores) == 1 and math.isfinite(scores[0])
        passed.append(_report("BGE reranker files and inference", reranker_ok,
                              f"{directory}; pinned artifact hashes and one CPU score verified"))
    except Exception as error:
        passed.append(False)
        print(f"[FAIL] BGE reranker files and inference: {type(error).__name__}; install/check rerank artifacts")

    if all(passed) and len(passed) == 6:
        print("READY: 可重排 A-D 实跑")
        return 0
    print(f"NOT READY: {sum(passed)}/{len(passed)} readiness checks passed")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
