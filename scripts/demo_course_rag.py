#!/usr/bin/env python3
"""Preflight and run a small live CourseRAG FastAPI demonstration.

The script deliberately reads only the task-provided DSN file.  It never prints
the DSN or model responses used during readiness probes.  A failed preflight
stops before the API process is started; the demo never substitutes a fake
service for missing PostgreSQL or Ollama dependencies.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DSN_PATH = Path.home() / "agent-work" / ".rag-dsn"
DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"
DEFAULT_API_HOST = "127.0.0.1"
DEFAULT_API_PORT = 8001
CHAT_MODEL = "qwen3.5:9b"
EMBEDDING_MODEL = "bge-m3:latest"
EXPECTED_DATABASE = "course_rag"


@dataclass(frozen=True)
class Check:
    label: str
    ok: bool
    detail: str


def _short_error(error: BaseException) -> str:
    """Return an error type without including URLs, DSNs, or response bodies."""

    return type(error).__name__


def _read_dsn(path: Path) -> str:
    """Read one non-empty DSN line from the exact task-provided file."""

    try:
        if not path.is_file():
            raise FileNotFoundError(path.name)
        line = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError) as error:
        raise RuntimeError(f"DSN file unavailable ({_short_error(error)})") from error
    dsn = line[0].strip() if line else ""
    if not dsn:
        raise RuntimeError("DSN file is empty")
    return dsn


def _json_request(url: str, *, method: str = "GET", payload: dict[str, Any] | None = None,
                  timeout: float = 5) -> dict[str, Any]:
    body = None if payload is None else json.dumps(payload).encode("utf-8")
    request = Request(url, data=body, method=method,
                      headers={"Content-Type": "application/json"} if body else {})
    with urlopen(request, timeout=timeout) as response:
        value = json.load(response)
    if not isinstance(value, dict):
        raise ValueError("response is not a JSON object")
    return value


def _normalise_model(name: str) -> str:
    tail = name.rsplit("/", 1)[-1]
    return name if ":" in tail else f"{name}:latest"


def _ollama_checks(base_url: str) -> tuple[list[Check], str | None]:
    checks: list[Check] = []
    base_url = base_url.rstrip("/")
    try:
        tags = _json_request(f"{base_url}/api/tags").get("models")
        if not isinstance(tags, list):
            raise ValueError("model list is missing")
        rows = [row for row in tags if isinstance(row, dict) and isinstance(row.get("name"), str)]
        by_tag = {_normalise_model(row["name"]): row for row in rows}
    except Exception as error:
        detail = f"Ollama endpoint unavailable ({_short_error(error)})"
        checks.extend([
            Check("Ollama model list", False, detail),
            Check(f"Ollama chat model {CHAT_MODEL}", False, "not checked"),
            Check(f"Ollama embedding model {EMBEDDING_MODEL}", False, "not checked"),
            Check("Ollama embedding model digest", False, "not checked"),
            Check("Ollama 1024-dimensional embedding probe", False, "not checked"),
        ])
        return checks, None

    chat_row = by_tag.get(CHAT_MODEL)
    chat_present = chat_row is not None
    checks.append(Check(f"Ollama chat model {CHAT_MODEL}", chat_present,
                        "installed" if chat_present else "missing"))
    chat_ready = False
    if chat_present:
        try:
            probe = _json_request(f"{base_url}/api/generate", method="POST", payload={
                "model": chat_row["name"], "prompt": "Reply with OK.", "stream": False,
                "think": False, "options": {"num_predict": 8},
            }, timeout=30)
            chat_ready = isinstance(probe.get("response"), str) and bool(probe["response"].strip())
        except Exception as error:
            checks.append(Check("Ollama chat generation probe", False,
                                f"probe failed ({_short_error(error)})"))
        else:
            checks.append(Check("Ollama chat generation probe", chat_ready,
                                "non-empty response" if chat_ready else "empty response"))
    else:
        checks.append(Check("Ollama chat generation probe", False, "model missing"))

    embedding_row = by_tag.get(EMBEDDING_MODEL)
    embedding_present = embedding_row is not None
    checks.append(Check(f"Ollama embedding model {EMBEDDING_MODEL}", embedding_present,
                        "installed" if embedding_present else "missing"))
    embedding_revision = None
    if embedding_present:
        digest = embedding_row.get("digest")
        if isinstance(digest, str):
            embedding_revision = digest.removeprefix("sha256:")
    revision_valid = isinstance(embedding_revision, str) and re.fullmatch(r"[a-f0-9]{64}", embedding_revision)
    checks.append(Check("Ollama embedding model digest", bool(revision_valid),
                        "valid SHA-256 digest" if revision_valid else "missing or malformed"))
    embedding_ready = False
    if embedding_present:
        try:
            probe = _json_request(f"{base_url}/api/embed", method="POST", payload={
                "model": embedding_row["name"],
                "input": ["CourseRAG readiness probe"],
                "truncate": False,
            }, timeout=30)
            vectors = probe.get("embeddings")
            vector = vectors[0] if isinstance(vectors, list) and len(vectors) == 1 else None
            embedding_ready = (isinstance(vector, list) and len(vector) == 1024
                               and all(isinstance(value, (int, float))
                                       and not isinstance(value, bool) and math.isfinite(value)
                                       for value in vector))
        except Exception as error:
            checks.append(Check("Ollama 1024-dimensional embedding probe", False,
                                f"probe failed ({_short_error(error)})"))
        else:
            checks.append(Check("Ollama 1024-dimensional embedding probe", embedding_ready,
                                "returned 1024 finite values" if embedding_ready
                                else "returned an unexpected vector"))
    else:
        checks.append(Check("Ollama 1024-dimensional embedding probe", False, "model missing"))
    return checks, embedding_revision


def _database_checks(dsn: str) -> list[Check]:
    labels = [
        "PostgreSQL DSN user rag_app",
        "PostgreSQL database course_rag",
        "PostgreSQL server version 17+",
        "pgvector extension",
        "course_rag schema and catalog tables",
        "rag core schema",
    ]
    try:
        import psycopg

        with psycopg.connect(dsn, connect_timeout=5,
                             options="-c statement_timeout=3000 -c lock_timeout=1000") as connection:
            row = connection.execute(
                """SELECT current_user, current_database(), current_setting('server_version_num')::int,
                          EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'vector'),
                          to_regclass('course_rag.courses') IS NOT NULL,
                          to_regclass('course_rag.materials') IS NOT NULL,
                          to_regclass('rag.collections') IS NOT NULL"""
            ).fetchone()
        user, database, version_num, vector, courses, materials, collections = row
        major = version_num // 10000
        return [
            Check(labels[0], user == "rag_app", "connected as rag_app" if user == "rag_app"
                  else "connected with another role"),
            Check(labels[1], database == EXPECTED_DATABASE,
                  "connected to course_rag" if database == EXPECTED_DATABASE else "wrong database"),
            Check(labels[2], major >= 17, f"PostgreSQL {major}"),
            Check(labels[3], vector is True, "installed" if vector else "extension missing"),
            Check(labels[4], courses and materials,
                  "courses and materials present" if courses and materials else "catalog tables missing"),
            Check(labels[5], collections, "rag.collections present" if collections
                  else "rag.collections missing"),
        ]
    except Exception as error:
        detail = f"connection/query failed ({_short_error(error)})"
        return [Check(label, False, detail) for label in labels]


def run_preflight(ollama_url: str = DEFAULT_OLLAMA_URL) -> tuple[list[Check], str | None, str | None]:
    checks: list[Check] = []
    token = os.environ.get("COURSE_RAG_TOKEN", "").strip()
    token_valid = bool(re.fullmatch(r"[A-Za-z0-9._~+-]{24,256}", token)) and not token.startswith("REPLACE_WITH_")
    checks.append(Check("CourseRAG bearer token", token_valid,
                        "valid local token" if token_valid
                        else "set COURSE_RAG_TOKEN to 24-256 URL-safe characters"))
    try:
        dsn = _read_dsn(DEFAULT_DSN_PATH)
    except RuntimeError as error:
        dsn = None
        checks.append(Check("rag_app DSN file", False, str(error)))
        checks.extend(Check(label, False, "not checked: DSN unavailable") for label in (
            "PostgreSQL DSN user rag_app", "PostgreSQL database course_rag",
            "PostgreSQL server version 17+", "pgvector extension",
            "course_rag schema and catalog tables", "rag core schema"))
    else:
        checks.append(Check("rag_app DSN file", True, "read from the task-provided file"))
        checks.extend(_database_checks(dsn))
    ollama, revision = _ollama_checks(ollama_url)
    checks.extend(ollama)
    return checks, revision, dsn


def _print_checks(checks: list[Check]) -> None:
    for check in checks:
        status = "PASS" if check.ok else "FAIL"
        print(f"[{status}] {check.label}: {check.detail}")


def _multipart(filename: str, data: bytes, content_type: str) -> tuple[bytes, str]:
    boundary = "----CourseRAGDemoBoundary"
    prefix = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; "
              f"filename=\"{filename}\"\r\nContent-Type: {content_type}\r\n\r\n").encode()
    return prefix + data + f"\r\n--{boundary}--\r\n".encode(), boundary


def _api_json(url: str, token: str, *, method: str = "GET", payload: Any = None,
              content_type: str = "application/json", timeout: float = 30) -> Any:
    body = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = Request(url, data=body, method=method,
                      headers={"Authorization": f"Bearer {token}", "Content-Type": content_type})
    with urlopen(request, timeout=timeout) as response:
        return json.load(response)


def _wait_for_health(base_url: str, process: subprocess.Popen[bytes], timeout: float = 45) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            return False
        try:
            with urlopen(f"{base_url}/healthz", timeout=2) as response:
                if response.status == 200:
                    return True
        except (HTTPError, URLError, TimeoutError, OSError):
            time.sleep(0.5)
    return False


def _report_startup_failure(process: subprocess.Popen[bytes], dsn: str, token: str) -> None:
    """Show startup diagnostics after removing credentials from child stderr."""

    if process.poll() is None:
        process.terminate()
    try:
        _, raw = process.communicate(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        _, raw = process.communicate(timeout=5)
    detail = raw.decode("utf-8", errors="replace") if raw else ""
    detail = detail.replace(dsn, "<redacted DSN>").replace(token, "<redacted token>")
    detail = re.sub(r"(?i)(postgres(?:ql)?://)[^\s'\"<>]+", r"\1<redacted>", detail)
    lines = [line.strip() for line in detail.splitlines() if line.strip()]
    print(f"[FAIL] FastAPI service startup: process exited with status {process.returncode}")
    if lines:
        print("Startup diagnostics (credentials redacted):")
        for line in lines[-8:]:
            print(f"  {line}")
    else:
        print("Startup diagnostics unavailable; check the listed PostgreSQL/schema and token prerequisites.")


def run_demo(*, dsn: str, embedding_revision: str, port: int,
             ollama_url: str, token: str) -> int:
    env = os.environ.copy()
    # These values are derived from the preflight, so the child does not depend
    # on a possibly stale .env model or database setting.  Vector retrieval is
    # sufficient for this smoke demo and avoids requiring optional reranker files.
    env.update({
        "RAG_DATABASE_URL": dsn,
        "COURSE_RAG_DATABASE_URL": dsn,
        "COURSE_RAG_TOKEN": token,
        "RAG_OLLAMA_BASE_URL": ollama_url,
        "RAG_CHAT_PROVIDER": "ollama",
        "RAG_CHAT_MODEL": CHAT_MODEL,
        "RAG_EMBEDDING_PROVIDER": "ollama",
        "RAG_EMBEDDING_MODEL": EMBEDDING_MODEL,
        "RAG_EMBEDDING_REVISION": embedding_revision or "",
        "RAG_EMBEDDING_DIMENSION": "1024",
        "RAG_RETRIEVAL_MODE": "vector",
        "RAG_VALIDATION_MODE": "gate",
    })
    host = DEFAULT_API_HOST
    base_url = f"http://{host}:{port}"
    command = [sys.executable, "-m", "uvicorn", "enterprise_rag.apps.course_rag.api:create_course_app",
               "--factory", "--host", host, "--port", str(port), "--no-access-log"]
    process = subprocess.Popen(command, cwd=ROOT, env=env,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        if not _wait_for_health(base_url, process):
            _report_startup_failure(process, dsn, token)
            return 1
        print(f"[PASS] FastAPI service: {base_url}/healthz")
        course = _api_json(f"{base_url}/courses", token, method="POST",
                           payload={"title": "一键演示课程", "term": "本地演示"})
        course_id = course["id"]
        chapter = _api_json(f"{base_url}/courses/{course_id}/chapters", token, method="POST",
                            payload={"title": "页面管理"})
        material = _api_json(f"{base_url}/courses/{course_id}/materials", token, method="POST",
                             payload={"title": "操作系统示例", "chapter_id": chapter["id"], "format": "pdf"})
        sample = (ROOT / "data/samples/course_memory.pdf").read_bytes()
        body, boundary = _multipart("course_memory.pdf", sample, "application/pdf")
        request = Request(f"{base_url}/courses/{course_id}/materials/{material['id']}/revisions",
                          data=body, method="POST",
                          headers={"Authorization": f"Bearer {token}",
                                   "Content-Type": f"multipart/form-data; boundary={boundary}"})
        with urlopen(request, timeout=120) as response:
            upload = json.load(response)
        print(f"[PASS] upload: status={upload.get('status', 'ready')} chunks={upload.get('chunk_count')}")

        answer = _api_json(f"{base_url}/courses/{course_id}/questions", token, method="POST",
                           payload={"question": "在 LRU 页面置换算法中，优先淘汰哪个页面？"}, timeout=180)
        print(f"[PASS] question: answer_status={answer.get('answer_status')} "
              f"refusal_reason={answer.get('refusal_reason')}")
        evidence = answer.get("evidence") or []
        if answer.get("answer_status") == "answered" and evidence:
            item = evidence[0]
            locator = item["locator"]
            source_url = (f"{base_url}/courses/{course_id}/sources/{item['source_id']}/"
                          f"{locator['version_id']}/{locator['unit_id']}")
            source = _api_json(source_url, token)
            excerpt = source["source_text"][locator["start"]:locator["end"]]
            print(f"[PASS] evidence: source_id={item['source_id']} page={locator.get('page')} "
                  f"excerpt={excerpt}")
        else:
            print("[FAIL] evidence: expected an answered response with source evidence")
            return 1
        refusal = _api_json(f"{base_url}/courses/{course_id}/questions", token, method="POST",
                            payload={"question": "火星服务器的资产编号是什么？"}, timeout=180)
        print(f"[PASS] refusal field: answer_status={refusal.get('answer_status')} "
              f"refusal_reason={refusal.get('refusal_reason')}")
        if refusal.get("answer_status") != "insufficient_evidence" or not refusal.get("refusal_reason"):
            print("[FAIL] refusal: the ungrounded example did not return an explicit refusal")
            return 1
        return 0
    except Exception as error:
        print(f"[FAIL] FastAPI demo request: {_short_error(error)}")
        return 1
    finally:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preflight-only", action="store_true", help="run checks without starting FastAPI")
    parser.add_argument("--ollama-url", default=os.environ.get("RAG_OLLAMA_BASE_URL", DEFAULT_OLLAMA_URL))
    parser.add_argument("--port", type=int, default=DEFAULT_API_PORT)
    args = parser.parse_args(argv)

    checks, revision, dsn = run_preflight(args.ollama_url)
    _print_checks(checks)
    if not all(check.ok for check in checks):
        print("NOT READY: fix the listed dependencies; FastAPI was not started.")
        return 1
    if args.preflight_only:
        print("READY: CourseRAG live demo prerequisites passed.")
        return 0
    if dsn is None:
        print("[FAIL] rag_app DSN file: not available after preflight")
        return 1
    token = os.environ.get("COURSE_RAG_TOKEN", "").strip()
    if len(token) < 24:
        print("[FAIL] COURSE_RAG_TOKEN: set a 24-256 character URL-safe token")
        return 1
    return run_demo(dsn=dsn, embedding_revision=revision or "", port=args.port,
                    ollama_url=args.ollama_url, token=token)


if __name__ == "__main__":
    raise SystemExit(main())
