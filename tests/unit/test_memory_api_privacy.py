"""EA-022: memory API log redaction, request correlation, and owner isolation."""

import logging
from pathlib import Path

from fastapi.testclient import TestClient

from enterprise_rag.apps.enterprise_agent.api import create_enterprise_app
from enterprise_rag.config import Settings


ANALYST_TOKEN = "memory-privacy-analyst-fixture-0001"
VIEWER_TOKEN = "memory-privacy-viewer-fixture-0002"
INVALID_TOKEN = "memory-privacy-invalid-fixture-0003"

THREAD_MARKER = "thread-privacy"
RUN_MARKER = "run-privacy"
BODY_MARKER = "body-marker-alpha"
FACT_MARKER = "fact-marker-beta"
QUERY_MARKER = "query-marker-gamma"
OCCURRED_AT = "2026-06-01T09:00:00+00:00"

APP_LOGGER = "enterprise_rag.api.main"
CORRELATION_MESSAGE = "request_id=%s method=%s route=%s status=%s elapsed_ms=%.1f"


def _settings() -> Settings:
    return Settings(
        _env_file=None,
        database_url="postgresql://unused",
        app_id="memory-api-privacy-test",
        collection_tokens={"operator": ANALYST_TOKEN},
        chat_provider="ollama",
        chat_model="unused",
        embedding_provider="ollama",
        embedding_model="unused",
        embedding_revision="a" * 64,
        embedding_dimension=3,
    )


def _app(db_path: Path):
    return create_enterprise_app(
        _settings(),
        object(),
        tools=object(),
        planner=lambda *_: None,
        analyst_token=ANALYST_TOKEN,
        viewer_token=VIEWER_TOKEN,
        enable_sessions=False,
        include_policy=False,
        memory_db_path=db_path,
    )


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _session_payload(
    *, thread_id: str = THREAD_MARKER, messages: list[dict] | None = None,
) -> dict:
    return {
        "thread_id": thread_id,
        "run_id": RUN_MARKER,
        "occurred_at": OCCURRED_AT,
        "messages": (
            messages if messages is not None
            else [{"role": "user", "content": f"请记住：{BODY_MARKER}"}]
        ),
        "facts": [{
            "kind": "fact",
            "fact_key": "fact:case",
            "content": f"{QUERY_MARKER} {FACT_MARKER}",
            "confidence": 0.9,
        }],
    }


def _sensitive_markers(extra: tuple[str, ...] = ()) -> tuple[str, ...]:
    return (
        ANALYST_TOKEN,
        VIEWER_TOKEN,
        INVALID_TOKEN,
        THREAD_MARKER,
        RUN_MARKER,
        BODY_MARKER,
        FACT_MARKER,
        QUERY_MARKER,
        *extra,
    )


def _assert_no_markers(value, markers: tuple[str, ...]) -> None:
    values = [value] if isinstance(value, str) else [str(item) for item in value]
    combined = "\n".join(values)
    leaked = [marker for marker in markers if marker in combined]
    assert not leaked, f"synthetic marker leaked ({len(leaked)} categories)"


def _positive_log_record(caplog, request_id: str):
    records = [
        record for record in caplog.records
        if record.name == APP_LOGGER and record.levelno == logging.INFO
    ]
    assert len(records) == 1, f"expected one application log record, got {len(records)}"
    record = records[0]
    assert record.msg == CORRELATION_MESSAGE
    assert isinstance(record.args, tuple) and len(record.args) == 5
    assert record.args[0] == request_id
    return record


def _call(
    client: TestClient,
    caplog,
    method: str,
    path: str,
    *,
    headers: dict[str, str] | None = None,
    params: dict[str, str] | None = None,
    json_body: dict | None = None,
    expected_status: int,
    expected_route: str,
    markers: tuple[str, ...],
    expected_error_code: str | None = None,
):
    caplog.clear()
    response = client.request(
        method, path, headers=headers, params=params, json=json_body,
    )

    assert response.status_code == expected_status, response.text
    request_id = response.headers["x-request-id"]
    assert len(request_id) == 32
    bytes.fromhex(request_id)
    assert response.headers["x-trace-id"] == request_id
    assert response.headers["cache-control"] == "private, no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["referrer-policy"] == "no-referrer"

    if expected_error_code is not None:
        payload = response.json()
        assert set(payload) == {"error", "request_id"}
        assert set(payload["error"]) == {"code", "message"}
        assert payload["request_id"] == request_id
        assert payload["error"]["code"] == expected_error_code
        if expected_status == 401:
            assert response.headers["www-authenticate"] == "Bearer"
    elif expected_status == 204:
        assert response.content == b""
    else:
        assert response.json() is not None

    record = _positive_log_record(caplog, request_id)
    assert record.args[1] == method
    assert record.args[2] == expected_route
    assert record.args[3] == expected_status
    assert isinstance(record.args[4], float)
    message = record.getMessage()
    assert message.startswith(
        f"request_id={request_id} method={method} route={expected_route} status={expected_status} "
    )

    _assert_no_markers(list(response.headers.items()), markers)
    if expected_error_code is not None:
        _assert_no_markers(response.text, markers)
    _assert_no_markers(record.msg, markers)
    _assert_no_markers(repr(record.args), markers)
    _assert_no_markers(message, markers)
    return response


def test_memory_api_privacy_matrix_and_log_correlation(tmp_path, caplog):
    db_path = tmp_path / "memory-privacy.sqlite3"
    analyst = _headers(ANALYST_TOKEN)
    viewer = _headers(VIEWER_TOKEN)
    markers = _sensitive_markers()

    with TestClient(_app(db_path)) as client, caplog.at_level(logging.INFO, logger=APP_LOGGER):
        written = _call(
            client, caplog, "POST", "/agent/memories/sessions",
            headers=analyst, json_body=_session_payload(),
            expected_status=201, expected_route="/agent/memories/sessions", markers=markers,
        )
        written_body = written.json()
        assert set(written_body) == {"episodic", "semantic", "superseded"}
        assert written_body["superseded"] == []

        episodic = written_body["episodic"]
        assert episodic["tier"] == "episodic"
        assert episodic["thread_id"] == THREAD_MARKER
        assert episodic["run_id"] == RUN_MARKER
        assert BODY_MARKER in episodic["content"]
        assert episodic["source_session"] == f"{THREAD_MARKER}/{RUN_MARKER}"
        assert episodic["source"].startswith(
            f"thread:{THREAD_MARKER}/run:{RUN_MARKER}/episodic:"
        )

        semantic = next(
            item for item in written_body["semantic"] if item["fact_key"] == "fact:case"
        )
        assert semantic["tier"] == "semantic"
        assert semantic["thread_id"] == THREAD_MARKER
        assert semantic["run_id"] == RUN_MARKER
        assert QUERY_MARKER in semantic["content"] and FACT_MARKER in semantic["content"]
        assert semantic["source"].endswith(f"semantic:{semantic['memory_id']}")

        episodic_id = episodic["memory_id"]
        semantic_id = semantic["memory_id"]
        assert episodic_id.startswith("ep-") and semantic_id.startswith("sem-")
        markers = _sensitive_markers((episodic_id, semantic_id))
        _assert_no_markers(list(written.headers.items()), markers)
        for record in caplog.records:
            if record.name == APP_LOGGER:
                _assert_no_markers(record.getMessage(), markers)
                _assert_no_markers(repr(record.args), markers)

        viewer_list = _call(
            client, caplog, "GET", "/agent/memories", headers=viewer,
            expected_status=200, expected_route="/agent/memories", markers=markers,
        )
        assert viewer_list.json() == {"working": [], "episodic": [], "semantic": []}

        context = _call(
            client, caplog, "GET", "/agent/memories/context", headers=analyst,
            params={"query": QUERY_MARKER}, expected_status=200,
            expected_route="/agent/memories/context", markers=markers,
        )
        context_body = context.json()
        assert context_body["query"] == QUERY_MARKER
        assert any(
            item["memory_id"] == semantic_id and FACT_MARKER in item["content"]
            for item in context_body["items"]
        )
        assert FACT_MARKER in context_body["rendered"]

        read = _call(
            client, caplog, "GET", f"/agent/memories/{semantic_id}", headers=analyst,
            expected_status=200, expected_route="/agent/memories/{memory_id}", markers=markers,
        )
        original_record = read.json()
        assert original_record["memory_id"] == semantic_id
        assert original_record["thread_id"] == THREAD_MARKER
        assert original_record["run_id"] == RUN_MARKER
        assert original_record["content"] == semantic["content"]

        cross_read = _call(
            client, caplog, "GET", f"/agent/memories/{semantic_id}", headers=viewer,
            expected_status=404, expected_route="/agent/memories/{memory_id}",
            expected_error_code="not_found", markers=markers,
        )
        assert cross_read.json()["error"]["message"] == "Memory not found."

        cross_delete = _call(
            client, caplog, "DELETE", f"/agent/memories/{semantic_id}", headers=viewer,
            expected_status=404, expected_route="/agent/memories/{memory_id}",
            expected_error_code="not_found", markers=markers,
        )
        assert cross_delete.json()["error"]["message"] == "Memory not found."

        unchanged = _call(
            client, caplog, "GET", f"/agent/memories/{semantic_id}", headers=analyst,
            expected_status=200, expected_route="/agent/memories/{memory_id}", markers=markers,
        )
        assert unchanged.json() == original_record

        missing_auth = _call(
            client, caplog, "GET", "/agent/memories",
            expected_status=401, expected_route="/agent/memories",
            expected_error_code="unauthorized", markers=markers,
        )
        assert missing_auth.json()["error"]["message"] == "EnterpriseAgent credentials are required."

        wrong_auth = _call(
            client, caplog, "GET", "/agent/memories", headers=_headers(INVALID_TOKEN),
            expected_status=401, expected_route="/agent/memories",
            expected_error_code="unauthorized", markers=markers,
        )
        assert wrong_auth.json()["error"]["message"] == "EnterpriseAgent credentials are required."

        validation = _call(
            client, caplog, "POST", "/agent/memories/sessions", headers=analyst,
            json_body=_session_payload(
                messages=[{"role": "invalid", "content": BODY_MARKER}],
            ),
            expected_status=422,
            expected_route="/agent/memories/sessions", expected_error_code="invalid_request",
            markers=markers,
        )
        assert validation.json()["error"]["message"] == "Invalid or missing request fields."

        deleted = _call(
            client, caplog, "DELETE", f"/agent/memories/{semantic_id}", headers=analyst,
            expected_status=204, expected_route="/agent/memories/{memory_id}", markers=markers,
        )
        assert deleted.content == b""

        gone = _call(
            client, caplog, "GET", f"/agent/memories/{semantic_id}", headers=analyst,
            expected_status=404, expected_route="/agent/memories/{memory_id}",
            expected_error_code="not_found", markers=markers,
        )
        assert gone.json()["error"]["message"] == "Memory not found."

        replay = _call(
            client, caplog, "POST", "/agent/memories/sessions", headers=analyst,
            json_body=_session_payload(), expected_status=409,
            expected_route="/agent/memories/sessions",
            expected_error_code="memory_source_deleted", markers=markers,
        )
        assert replay.json()["error"]["message"] == (
            "Memories for this thread and run were deleted. Submit new memories with a new run ID."
        )
