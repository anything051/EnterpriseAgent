#!/bin/sh
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$ROOT"

MODE=${1:-up}
ENV_FILE=${ENV_FILE:-.env.release}
PROJECT=${COMPOSE_PROJECT_NAME:-enterprise-rag-037-smoke}

if [ -f "$ENV_FILE" ]; then
  compose() { docker compose --env-file "$ENV_FILE" -f compose.release.yaml -p "$PROJECT" "$@"; }
else
  compose() { docker compose -f compose.release.yaml -p "$PROJECT" "$@"; }
fi

compose config --quiet
echo "[PASS] docker compose config"

if [ "$MODE" = "--config-only" ] || [ "$MODE" = "config" ]; then
  exit 0
fi

: "${COURSE_SMOKE_USERNAME:?Set COURSE_SMOKE_USERNAME to an admin account in COURSE_RAG_USERS}"
: "${COURSE_SMOKE_PASSWORD:?Set COURSE_SMOKE_PASSWORD for the smoke admin account}"
: "${COURSE_SMOKE_MEMBER_USERNAME:?Set COURSE_SMOKE_MEMBER_USERNAME to a member account in COURSE_RAG_USERS}"
: "${COURSE_SMOKE_MEMBER_PASSWORD:?Set COURSE_SMOKE_MEMBER_PASSWORD for the smoke member account}"

compose up -d --wait --build course-db course-api course-ui
echo "[PASS] course-db, course-api and course-ui are healthy"

export SMOKE_API_URL="http://127.0.0.1:${COURSE_RELEASE_API_PORT:-8001}"
export SMOKE_UI_URL="http://127.0.0.1:${COURSE_RELEASE_UI_PORT:-8501}"

UV_CACHE_DIR=${UV_CACHE_DIR:-/tmp/uv-cache} uv run --locked python - <<'PY'
import json
import os
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

API = os.environ["SMOKE_API_URL"].rstrip("/")
UI = os.environ["SMOKE_UI_URL"].rstrip("/")
OPENER = build_opener(ProxyHandler({}))


def call(method, path, headers=None, payload=None, expected=(200,), base=API):
    body = None if payload is None else json.dumps(payload).encode("utf-8")
    request_headers = {"Accept": "application/json", **(headers or {})}
    if body is not None:
        request_headers["Content-Type"] = "application/json"
    request = Request(base + path, data=body, headers=request_headers, method=method)
    try:
        response = OPENER.open(request, timeout=15)
        status = response.status
        response_headers = response.headers
        raw = response.read().decode("utf-8")
    except HTTPError as error:
        status = error.code
        response_headers = error.headers
        raw = error.read().decode("utf-8")
    if status not in expected:
        raise AssertionError(f"{method} {path}: expected {expected}, got {status}: {raw[:200]}")
    return status, response_headers, raw


def login(username, password):
    _, _, raw = call("POST", "/auth/login", payload={"username": username, "password": password})
    return {"Authorization": "Bearer " + json.loads(raw)["token"]}


def parse_sse(raw):
    events = []
    event = "message"
    data = []
    for line in raw.splitlines():
        if not line:
            if data:
                events.append((event, json.loads("\n".join(data))))
            event, data = "message", []
        elif line.startswith("event:"):
            event = line.removeprefix("event:").strip()
        elif line.startswith("data:"):
            data.append(line.removeprefix("data:").strip())
    return events


for path in ("/healthz", "/readyz"):
    call("GET", path)
call("GET", "/_stcore/health", base=UI)
print("[PASS] API healthz, readyz and Streamlit health")

call("POST", "/auth/login", payload={"username": os.environ["COURSE_SMOKE_USERNAME"], "password": "wrong"},
     expected=(401,))
admin = login(os.environ["COURSE_SMOKE_USERNAME"], os.environ["COURSE_SMOKE_PASSWORD"])
member = login(os.environ["COURSE_SMOKE_MEMBER_USERNAME"], os.environ["COURSE_SMOKE_MEMBER_PASSWORD"])
print("[PASS] password login and wrong-password rejection")

_, _, raw = call("POST", "/courses", member, {"title": "037 member smoke", "term": "2026"}, expected=(201,))
member_course = json.loads(raw)["id"]
_, _, raw = call("POST", "/courses", admin, {"title": "037 admin smoke", "term": "2026"}, expected=(201,))
admin_course = json.loads(raw)["id"]
call("GET", f"/courses/{admin_course}", member, expected=(404,))
call("GET", f"/courses/{member_course}", admin)
call("GET", "/evaluations", member, expected=(403,))
call("GET", f"/sessions?course_id={admin_course}", member, expected=(404,))
_, _, raw = call("POST", "/sessions", member, {"course_id": member_course, "title": "037 stream smoke"},
                 expected=(201,))
session_id = json.loads(raw)["session_id"]
call("GET", f"/sessions/{session_id}", admin, expected=(404,))
print("[PASS] member/admin RBAC and course/session isolation")

_, headers, raw = call("POST", f"/sessions/{session_id}/questions/stream", member,
                       {"question": "在 LRU 页面置换算法中，优先淘汰哪个页面？"})
if not headers.get("Content-Type", "").startswith("text/event-stream"):
    raise AssertionError("Streaming endpoint did not return text/event-stream")
events = parse_sse(raw)
names = [name for name, _ in events]
answer = next(payload for name, payload in events if name == "answer")
if not {"status", "delta", "refusal", "answer", "done"}.issubset(names):
    raise AssertionError(f"Missing stream events: {names}")
if answer["answer_status"] != "insufficient_evidence" or answer["refusal_reason"] != "no_candidates":
    raise AssertionError("Empty course stream did not emit the expected refusal")
if "".join(payload["text"] for name, payload in events if name == "delta") != answer["answer"]:
    raise AssertionError("Streamed deltas do not reconstruct the final answer")
_, _, raw = call("GET", f"/sessions/{session_id}", member)
if len(json.loads(raw)["messages"]) != 2:
    raise AssertionError("Session messages were not persisted")
print(f"[PASS] SSE stream and refusal state: events={len(events)} deltas={names.count('delta')}")
print("SMOKE PASS: frontend, RBAC, session isolation and streaming checks passed")
PY

echo "Smoke project '$PROJECT' remains running for inspection."
echo "Cleanup: docker compose -f compose.release.yaml -p '$PROJECT' down"
