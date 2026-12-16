"""Create a private, ignored .env using installed local Ollama model metadata."""

from __future__ import annotations

import getpass
import json
import os
from pathlib import Path
import secrets
import sys
from urllib.error import URLError
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"
DEFAULT_CHAT_MODEL = "qwen3.5:9b"
DEFAULT_EMBEDDING_MODEL = "bge-m3:latest"


def _request_json(url: str, payload: dict | None = None) -> dict:
    data = None if payload is None else json.dumps(payload).encode()
    request = Request(url, data=data, headers={"Content-Type": "application/json"})
    with urlopen(request, timeout=8) as response:
        result = json.load(response)
    if not isinstance(result, dict):
        raise ValueError("Ollama returned a non-object response")
    return result


def _model_tag(name: str) -> str:
    tail = name.rsplit("/", 1)[-1]
    return name if ":" in tail else f"{name}:latest"


def _dotenv(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def main() -> int:
    target = ROOT / ".env"
    if target.exists():
        print("Refusing to overwrite the existing .env.", file=sys.stderr)
        return 2

    ollama_url = os.environ.get("RAG_OLLAMA_BASE_URL", DEFAULT_OLLAMA_URL).rstrip("/")
    chat_model = os.environ.get("RAG_CHAT_MODEL", DEFAULT_CHAT_MODEL)
    embedding_model = os.environ.get("RAG_EMBEDDING_MODEL", DEFAULT_EMBEDDING_MODEL)
    try:
        tags = _request_json(f"{ollama_url}/api/tags").get("models", [])
        if not isinstance(tags, list):
            raise ValueError("Ollama /api/tags response has no model list")
    except (OSError, URLError, ValueError) as error:
        print(f"Cannot read local Ollama model metadata ({type(error).__name__}).", file=sys.stderr)
        return 1

    by_name = {item.get("name"): item for item in tags if isinstance(item, dict)}
    chat_tag = _model_tag(chat_model)
    embedding_tag = _model_tag(embedding_model)
    if chat_tag not in by_name or embedding_tag not in by_name:
        print("Required Ollama models are missing: "
              f"chat={chat_tag in by_name}, embedding={embedding_tag in by_name}.", file=sys.stderr)
        return 1
    revision = by_name[embedding_tag].get("digest", "").removeprefix("sha256:")
    if len(revision) != 64 or any(character not in "0123456789abcdef" for character in revision):
        print("Ollama returned an invalid embedding model digest.", file=sys.stderr)
        return 1

    database_url = os.environ.get("RAG_DATABASE_URL", "").strip()
    if not database_url and sys.stdin.isatty():
        database_url = getpass.getpass(
            "Database URL for the existing least-privilege postgres/course_rag login: "
        ).strip()
    if not database_url:
        print("RAG_DATABASE_URL is unset; export it or run this script interactively.", file=sys.stderr)
        return 2

    token = secrets.token_hex(24)
    token_map = json.dumps({"course-demo": token}, separators=(",", ":"))
    values = [
        ("RAG_DATABASE_URL", _dotenv(database_url)),
        ("RAG_APP_ID", "course-rag-local"),
        ("RAG_COLLECTION_TOKENS", token_map),
        ("RAG_OLLAMA_BASE_URL", ollama_url),
        ("RAG_CHAT_PROVIDER", "ollama"),
        ("RAG_CHAT_MODEL", chat_model),
        ("RAG_CHAT_TIMEOUT", "90"),
        ("RAG_EMBEDDING_PROVIDER", "ollama"),
        ("RAG_EMBEDDING_MODEL", embedding_model),
        ("RAG_EMBEDDING_REVISION", revision),
        ("RAG_EMBEDDING_DIMENSION", "1024"),
        ("RAG_EMBEDDING_TIMEOUT", "30"),
        ("RAG_RERANKER_DIR", str(ROOT / ".rag-models" / "bge")),
        ("RAG_RERANKER_TIMEOUT", "8"),
        ("RAG_RETRIEVAL_MODE", "hybrid"),
        ("RAG_VALIDATION_MODE", "gate"),
    ]
    content = "# Generated locally; ignored by git. Do not share this file.\n"
    content += "\n".join(f"{key}={value}" for key, value in values) + "\n"
    try:
        with target.open("x", encoding="utf-8") as stream:
            stream.write(content)
        target.chmod(0o600)
    except FileExistsError:
        print("Refusing to overwrite the existing .env.", file=sys.stderr)
        return 2

    print(f"Created private local configuration: {target}")
    print("The collection token was generated locally; its value was not printed.")
    print("Next run: uv run --extra rerank python scripts/check_rag_env.py")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
