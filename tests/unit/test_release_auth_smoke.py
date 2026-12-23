"""Offline checks for the dual-application release auth smoke script."""

import email.message
import importlib.util
import io
import json
from pathlib import Path
from urllib.request import HTTPHandler, HTTPRedirectHandler

from fastapi.testclient import TestClient

from enterprise_rag.apps.course_rag.api import create_course_app
from enterprise_rag.apps.course_rag.auth import UserRecord, hash_password
from enterprise_rag.config import Settings


ROOT = Path(__file__).resolve().parents[2]
SECRET = "course-rag-auth-smoke-test-secret-0123456789"
PASSWORD = "course-auth-smoke-password-123"
ANALYST = "enterprise-analyst-smoke-token-000000000000"
VIEWER = "enterprise-viewer-smoke-token-00000000000000"
COURSE_TOKEN = "issued-course-session-token-for-tests"
COURSE_PORT = 18001
ENTERPRISE_PORT = 18002
DETAIL_MARKER = "SYNTHETIC-DETAIL-MARKER-4f9c2a"
ERROR_CODE_MARKER = "SYNTHETIC-ERROR-CODE-MARKER-7b1e3d"


def load_auth_smoke():
    path = ROOT / "tools" / "release" / "auth_smoke.py"
    spec = importlib.util.spec_from_file_location("release_auth_smoke", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


auth_smoke = load_auth_smoke()


class _FakeCatalog:
    def list_courses(self, *args, **kwargs):
        return []


class _FakeCourseSessionStore:
    pass


def _settings(app_id: str) -> Settings:
    return Settings(
        _env_file=None, app_id=app_id, database_url="postgresql://fixture",
        collection_tokens={"operator": "fixture-only-authorization-token"},
        chat_provider="ollama", chat_model="fixture", embedding_provider="ollama",
        embedding_model="fixture", embedding_revision="a" * 64, embedding_dimension=1,
    )


def _course_app(tmp_path):
    users = {"ci-admin": UserRecord(role="admin", password_hash=hash_password(PASSWORD))}
    return create_course_app(
        _settings("course-auth-smoke-test"), object(), catalog=_FakeCatalog(), auth_secret=SECRET,
        users=users, session_store=_FakeCourseSessionStore(), evaluation_root=tmp_path,
    )


class _TestClientAdapter:
    def __init__(self, client: TestClient):
        self.client = client

    def request(self, method, path, *, headers=None, json_body=None):
        response = self.client.request(method, path, headers=headers, json=json_body)
        return auth_smoke.HttpResponse(response.status_code, response.content,
                                       response.headers.get("content-type", ""))


class _StubClient:
    def __init__(self, handler):
        self.handler = handler
        self.requests = []

    def request(self, method, path, *, headers=None, json_body=None):
        self.requests.append((method, path, headers, json_body))
        return self.handler(method, path, headers, json_body)


class _StubResponse:
    def __init__(self, status: int, body: bytes = b"", headers=None):
        self.status = status
        self.code = status
        self.msg = "stub"
        self.body = body
        self.headers = email.message.Message()
        for name, value in (headers or {}).items():
            self.headers[name] = value
        self._fp = io.BytesIO(body)

    def info(self):
        return self.headers

    def read(self, amount=None):
        return self._fp.read(amount)

    def close(self):
        self._fp.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


class _StubHttpHandler(HTTPHandler):
    """Transport-level stub for urllib so no socket is ever opened."""

    def __init__(self, response_factory):
        self.response_factory = response_factory
        self.requests: list[str] = []

    def http_open(self, req):
        self.requests.append(req.full_url)
        return self.response_factory()


def _json(status: int, payload) -> "auth_smoke.HttpResponse":
    return auth_smoke.HttpResponse(status, json.dumps(payload).encode("utf-8"), "application/json")


def _happy_handler(method, path, headers, json_body):
    auth = (headers or {}).get("Authorization", "")
    if path == "/auth/login":
        if json_body["password"] == PASSWORD:
            return _json(200, {"token": COURSE_TOKEN, "token_type": "bearer", "expires_in": 3600,
                               "user": {"username": json_body["username"], "role": "admin"}})
        return _json(401, {"detail": "Invalid username or password."})
    if path == "/courses":
        if auth == f"Bearer {COURSE_TOKEN}":
            return _json(200, [])
        return _json(401, {"detail": "CourseRAG authentication is required."})
    if path == "/agent/threads":
        if auth == f"Bearer {ANALYST}":
            return _json(200, [])
        return _json(401, {"detail": "EnterpriseAgent credentials are required."})
    return _json(404, {"detail": "Not found."})


def _smoke_settings(**overrides) -> dict[str, str]:
    values = {
        "COURSE_SMOKE_USERNAME": "ci-admin",
        "COURSE_SMOKE_PASSWORD": PASSWORD,
        "ENTERPRISE_ANALYST_TOKEN": ANALYST,
        "ENTERPRISE_VIEWER_TOKEN": VIEWER,
        "COURSE_RAG_USERS": json.dumps({"ci-admin": {"role": "admin", "password_hash": "unused"}}),
        "COURSE_RELEASE_API_PORT": str(COURSE_PORT),
        "ENTERPRISE_RELEASE_API_PORT": str(ENTERPRISE_PORT),
    }
    values.update(overrides)
    return values


def _factory_for(handler):
    def factory(base_url: str):
        assert base_url in (f"http://127.0.0.1:{COURSE_PORT}", f"http://127.0.0.1:{ENTERPRISE_PORT}")
        return _StubClient(handler)
    return factory


def _statuses(record) -> dict[str, str]:
    return {item["case"]: item["status"] for item in record["cases"]}


class _EnterpriseAuthStub:
    """Stands in for the enterprise API without importing the agent extra."""

    def request(self, method, path, *, headers=None, json_body=None):
        auth = (headers or {}).get("Authorization", "")
        if path == "/agent/threads":
            if auth == f"Bearer {ANALYST}":
                return _json(200, [])
            return _json(401, {"detail": "EnterpriseAgent credentials are required."})
        return _json(404, {"detail": "Not found."})


def test_smoke_passes_with_real_course_authentication(tmp_path):
    with TestClient(_course_app(tmp_path)) as course:
        adapters = {
            f"http://127.0.0.1:{COURSE_PORT}": _TestClientAdapter(course),
            f"http://127.0.0.1:{ENTERPRISE_PORT}": _EnterpriseAuthStub(),
        }
        record = auth_smoke.run_smoke(_smoke_settings(), client_factory=lambda base_url: adapters[base_url])

    assert record["ok"] is True
    assert _statuses(record) == {
        "course_login_success": "passed",
        "course_login_wrong_password_rejected": "passed",
        "course_list_authorized": "passed",
        "enterprise_thread_list_authorized": "passed",
        "course_token_rejected_by_enterprise": "passed",
        "enterprise_token_rejected_by_course": "passed",
    }
    serialized = json.dumps(record, ensure_ascii=False)
    for secret in (PASSWORD, ANALYST, VIEWER, COURSE_TOKEN, SECRET):
        assert secret not in serialized


def test_smoke_passes_with_expected_request_shapes():
    clients = []

    def factory(base_url: str):
        client = _StubClient(_happy_handler)
        clients.append((base_url, client))
        return client

    record = auth_smoke.run_smoke(_smoke_settings(), client_factory=factory)

    assert record["ok"] is True
    by_url = dict(clients)
    course_requests = [(method, path) for method, path, _, _ in
                       by_url[f"http://127.0.0.1:{COURSE_PORT}"].requests]
    assert course_requests == [
        ("POST", "/auth/login"), ("POST", "/auth/login"), ("GET", "/courses"), ("GET", "/courses"),
    ]
    enterprise_requests = [(method, path) for method, path, _, _ in
                           by_url[f"http://127.0.0.1:{ENTERPRISE_PORT}"].requests]
    assert enterprise_requests == [("GET", "/agent/threads"), ("GET", "/agent/threads")]
    wrong_probe = by_url[f"http://127.0.0.1:{COURSE_PORT}"].requests[1][3]
    assert wrong_probe["username"] == "ci-admin" and wrong_probe["password"] != PASSWORD


def test_smoke_fails_when_wrong_password_is_accepted():
    def handler(method, path, headers, json_body):
        if path == "/auth/login":
            return _json(200, {"token": COURSE_TOKEN, "token_type": "bearer", "expires_in": 3600,
                               "user": {"username": "ci-admin", "role": "admin"}})
        return _happy_handler(method, path, headers, json_body)

    record = auth_smoke.run_smoke(_smoke_settings(), client_factory=_factory_for(handler))

    assert record["ok"] is False
    assert _statuses(record)["course_login_wrong_password_rejected"] == "failed"


def test_smoke_fails_when_login_is_rejected():
    def handler(method, path, headers, json_body):
        if path == "/auth/login":
            return _json(401, {"detail": "Invalid username or password."})
        return _happy_handler(method, path, headers, json_body)

    record = auth_smoke.run_smoke(_smoke_settings(), client_factory=_factory_for(handler))

    assert record["ok"] is False
    statuses = _statuses(record)
    assert statuses["course_login_success"] == "failed"
    assert statuses["course_list_authorized"] == "failed"
    assert statuses["course_token_rejected_by_enterprise"] == "failed"


def test_smoke_fails_when_course_token_is_accepted_by_enterprise():
    def handler(method, path, headers, json_body):
        if path == "/agent/threads":
            return _json(200, [])
        return _happy_handler(method, path, headers, json_body)

    record = auth_smoke.run_smoke(_smoke_settings(), client_factory=_factory_for(handler))

    assert record["ok"] is False
    assert _statuses(record)["course_token_rejected_by_enterprise"] == "failed"


def test_smoke_fails_when_enterprise_token_is_accepted_by_course():
    def handler(method, path, headers, json_body):
        if path == "/courses":
            return _json(200, [])
        return _happy_handler(method, path, headers, json_body)

    record = auth_smoke.run_smoke(_smoke_settings(), client_factory=_factory_for(handler))

    assert record["ok"] is False
    assert _statuses(record)["enterprise_token_rejected_by_course"] == "failed"


def test_smoke_fails_when_list_response_is_not_a_list():
    def handler(method, path, headers, json_body):
        if path in {"/courses", "/agent/threads"}:
            return _json(200, {"items": []})
        return _happy_handler(method, path, headers, json_body)

    record = auth_smoke.run_smoke(_smoke_settings(), client_factory=_factory_for(handler))

    assert record["ok"] is False
    assert _statuses(record)["course_list_authorized"] == "failed"
    assert _statuses(record)["enterprise_thread_list_authorized"] == "failed"


def test_env_file_parsing_and_default_username_resolution(tmp_path):
    env_file = tmp_path / "release.env"
    users = json.dumps({"ci-admin": {"role": "admin", "password_hash": "unused"}},
                       separators=(",", ":"))
    env_file.write_text(
        "\n".join([
            "# comment",
            "ENTERPRISE_ANALYST_TOKEN=analyst-token-value",
            f"COURSE_RAG_USERS='{users}'",
            "COURSE_RELEASE_API_PORT=18101",
        ]) + "\n",
        encoding="utf-8",
    )
    settings = auth_smoke.load_settings(env_file, environ={"COURSE_SMOKE_PASSWORD": PASSWORD})

    assert settings["ENTERPRISE_ANALYST_TOKEN"] == "analyst-token-value"
    assert settings["COURSE_RELEASE_API_PORT"] == "18101"
    assert auth_smoke.resolve_credentials(settings) == {
        "username": "ci-admin", "password": PASSWORD, "analyst_token": "analyst-token-value",
    }
    assert auth_smoke._local_url(settings, "COURSE_RELEASE_API_PORT", 8001) == "http://127.0.0.1:18101"
    assert auth_smoke._local_url(settings, "ENTERPRISE_RELEASE_API_PORT", 8002) == "http://127.0.0.1:8002"


def test_missing_credentials_are_reported_without_values(tmp_path):
    settings = _smoke_settings(COURSE_SMOKE_PASSWORD="")
    try:
        auth_smoke.resolve_credentials(settings)
    except ValueError as error:
        assert "COURSE_SMOKE_PASSWORD" in str(error)
        assert PASSWORD not in str(error) and ANALYST not in str(error)
    else:
        raise AssertionError("Missing COURSE_SMOKE_PASSWORD must be rejected")


def test_main_returns_failure_code_and_never_prints_credentials(tmp_path, monkeypatch, capsys):
    env_file = tmp_path / "release.env"
    users = json.dumps({"ci-admin": {"role": "admin", "password_hash": "unused"}},
                       separators=(",", ":"))
    env_file.write_text(
        "\n".join([
            f"ENTERPRISE_ANALYST_TOKEN={ANALYST}",
            f"COURSE_RAG_USERS='{users}'",
        ]) + "\n",
        encoding="utf-8",
    )
    monkeypatch.delenv("COURSE_SMOKE_USERNAME", raising=False)
    monkeypatch.delenv("ENTERPRISE_ANALYST_TOKEN", raising=False)
    monkeypatch.setenv("COURSE_SMOKE_PASSWORD", PASSWORD)

    def failing_handler(method, path, headers, json_body):
        if path == "/auth/login":
            return _json(200, {"token": COURSE_TOKEN, "token_type": "bearer", "expires_in": 3600,
                               "user": {"username": "ci-admin", "role": "admin"}})
        if path == "/courses":
            return _json(200, [])
        return _json(200, [])

    monkeypatch.setattr(auth_smoke, "HttpClient", lambda base_url: _StubClient(failing_handler))
    output = tmp_path / "auth-smoke.json"
    code = auth_smoke.main(["--env-file", str(env_file), "--output", str(output)])

    captured = capsys.readouterr()
    assert code == 1
    assert "course_login_wrong_password_rejected failed" in captured.out
    combined = captured.out + captured.err + output.read_text(encoding="utf-8")
    for secret in (PASSWORD, ANALYST, COURSE_TOKEN):
        assert secret not in combined
    record = json.loads(output.read_text(encoding="utf-8"))
    assert record["ok"] is False


def test_main_returns_zero_when_all_checks_pass(tmp_path, monkeypatch, capsys):
    env_file = tmp_path / "release.env"
    env_file.write_text(f"ENTERPRISE_ANALYST_TOKEN={ANALYST}\n", encoding="utf-8")
    monkeypatch.delenv("ENTERPRISE_ANALYST_TOKEN", raising=False)
    monkeypatch.setenv("COURSE_SMOKE_USERNAME", "ci-admin")
    monkeypatch.setenv("COURSE_SMOKE_PASSWORD", PASSWORD)
    monkeypatch.setattr(auth_smoke, "HttpClient", lambda base_url: _StubClient(_happy_handler))

    code = auth_smoke.main(["--env-file", str(env_file)])

    captured = capsys.readouterr()
    assert code == 0
    assert captured.out.count("passed") == 6
    assert PASSWORD not in captured.out and ANALYST not in captured.out


def test_main_reports_missing_configuration(tmp_path, monkeypatch, capsys):
    env_file = tmp_path / "release.env"
    env_file.write_text(f"ENTERPRISE_ANALYST_TOKEN={ANALYST}\n", encoding="utf-8")
    monkeypatch.delenv("ENTERPRISE_ANALYST_TOKEN", raising=False)
    monkeypatch.delenv("COURSE_SMOKE_USERNAME", raising=False)
    monkeypatch.delenv("COURSE_SMOKE_PASSWORD", raising=False)

    code = auth_smoke.main(["--env-file", str(env_file)])

    captured = capsys.readouterr()
    assert code == 2
    assert "COURSE_SMOKE_PASSWORD" in captured.err
    assert ANALYST not in captured.err


def test_failure_output_does_not_echo_response_detail_or_error_code(tmp_path, monkeypatch, capsys):
    env_file = tmp_path / "release.env"
    env_file.write_text(f"ENTERPRISE_ANALYST_TOKEN={ANALYST}\n", encoding="utf-8")
    monkeypatch.delenv("ENTERPRISE_ANALYST_TOKEN", raising=False)
    monkeypatch.setenv("COURSE_SMOKE_USERNAME", "ci-admin")
    monkeypatch.setenv("COURSE_SMOKE_PASSWORD", PASSWORD)

    def handler(method, path, headers, json_body):
        auth = (headers or {}).get("Authorization", "")
        if path == "/auth/login":
            if json_body["password"] == PASSWORD:
                return _json(200, {"token": COURSE_TOKEN, "token_type": "bearer",
                                   "user": {"username": "ci-admin", "role": "admin"}})
            return _json(401, {"detail": "Invalid username or password."})
        if path == "/courses":
            if auth == f"Bearer {COURSE_TOKEN}":
                return _json(500, {"detail": f"{DETAIL_MARKER} internal diagnostics"})
            return _json(401, {"detail": "CourseRAG authentication is required."})
        if path == "/agent/threads":
            if auth == f"Bearer {ANALYST}":
                return _json(403, {"error": {"code": f"{ERROR_CODE_MARKER} forbidden"}})
            return _json(401, {"detail": "EnterpriseAgent credentials are required."})
        return _json(404, {"detail": "Not found."})

    monkeypatch.setattr(auth_smoke, "HttpClient", lambda base_url: _StubClient(handler))
    output = tmp_path / "auth-smoke.json"
    code = auth_smoke.main(["--env-file", str(env_file), "--output", str(output)])

    captured = capsys.readouterr()
    combined = captured.out + captured.err + output.read_text(encoding="utf-8")
    assert code == 1
    assert "course_list_authorized failed GET /courses: expected HTTP 200, got 500" in captured.out
    assert ("enterprise_thread_list_authorized failed GET /agent/threads: "
            "expected HTTP 200, got 403") in captured.out
    assert DETAIL_MARKER not in combined
    assert ERROR_CODE_MARKER not in combined
    record = json.loads(output.read_text(encoding="utf-8"))
    assert record["ok"] is False
    failed = {item["case"]: item["detail"] for item in record["cases"] if item["status"] == "failed"}
    assert failed == {
        "course_list_authorized": "GET /courses: expected HTTP 200, got 500",
        "enterprise_thread_list_authorized": "GET /agent/threads: expected HTTP 200, got 403",
    }


def test_http_client_rejects_redirect_without_second_request():
    target = f"http://127.0.0.1:{COURSE_PORT}/redirected"
    stub = _StubHttpHandler(lambda: _StubResponse(302, headers={"Location": target}))
    client = auth_smoke.HttpClient(f"http://127.0.0.1:{COURSE_PORT}")
    client._opener.handle_open["http"] = [stub]

    response = client.request("GET", "/courses")

    assert response.status == 302
    assert stub.requests == [f"http://127.0.0.1:{COURSE_PORT}/courses"]


def test_smoke_fails_on_redirect_and_never_follows_it():
    target = f"http://127.0.0.1:{COURSE_PORT}/redirected"
    stub = _StubHttpHandler(lambda: _StubResponse(302, headers={"Location": target}))

    def factory(base_url: str):
        client = auth_smoke.HttpClient(base_url)
        client._opener.handle_open["http"] = [stub]
        return client

    record = auth_smoke.run_smoke(_smoke_settings(), client_factory=factory)

    assert record["ok"] is False
    assert _statuses(record)["course_login_success"] == "failed"
    assert all(not url.endswith("/redirected") for url in stub.requests)


def test_default_http_client_opener_uses_no_redirect_handler():
    client = auth_smoke.HttpClient(f"http://127.0.0.1:{COURSE_PORT}")
    redirect_handlers = [handler for handler in client._opener.handlers
                         if isinstance(handler, HTTPRedirectHandler)]
    assert redirect_handlers
    for handler in redirect_handlers:
        assert handler.redirect_request(None, None, 302, "Found", {},
                                        f"http://127.0.0.1:{COURSE_PORT}/next") is None
