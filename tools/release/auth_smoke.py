"""Verify dual-application login, authorized reads, and cross-application rejection.

The script reuses the ephemeral release fixture created by ``ci_fixture.py``.
It uses only the standard library so the release CI job can run it without
installing project extras, and it never prints or persists credentials.
"""

import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import secrets
import sys
from time import perf_counter
from typing import Callable, Mapping
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener


DEFAULT_COURSE_PORT = 8001
DEFAULT_ENTERPRISE_PORT = 8002
DEFAULT_TIMEOUT = 15.0
DETAIL_LIMIT = 80


class SmokeFailure(AssertionError):
    """A smoke check assertion failed."""


def check_value(condition, message: str) -> None:
    if not condition:
        raise SmokeFailure(message)


@dataclass(frozen=True)
class HttpResponse:
    status: int
    body: bytes
    content_type: str = ""

    def json(self):
        return json.loads(self.body.decode("utf-8"))


class HttpClient:
    """Minimal urllib JSON client bound to one API base URL."""

    def __init__(self, base_url: str, *, timeout: float = DEFAULT_TIMEOUT, opener=None):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._opener = opener or build_opener(ProxyHandler({}))

    def request(self, method: str, path: str, *, headers=None, json_body=None) -> HttpResponse:
        request_headers = {"Accept": "application/json", **(headers or {})}
        data = None
        if json_body is not None:
            data = json.dumps(json_body).encode("utf-8")
            request_headers["Content-Type"] = "application/json"
        request = Request(self.base_url + path, data=data, headers=request_headers, method=method)
        try:
            with self._opener.open(request, timeout=self.timeout) as response:
                return HttpResponse(response.status, response.read(),
                                    response.headers.get("content-type", ""))
        except HTTPError as error:
            try:
                body = error.read()
            finally:
                error.close()
            return HttpResponse(error.code, body, error.headers.get("content-type", ""))


def parse_env_file(path: Path) -> dict[str, str]:
    """Parse KEY=VALUE lines, including single-quoted fixture values."""

    values: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        name, separator, value = line.partition("=")
        if not separator:
            continue
        name = name.strip()
        if name.startswith("export "):
            name = name[len("export "):].strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        values[name] = value
    return values


def load_settings(env_file: Path, environ: Mapping[str, str] | None = None) -> dict[str, str]:
    merged = parse_env_file(env_file)
    for name, value in (os.environ if environ is None else environ).items():
        if value:
            merged[name] = value
    return merged


def resolve_credentials(settings: Mapping[str, str]) -> dict[str, str]:
    analyst_token = settings.get("ENTERPRISE_ANALYST_TOKEN", "").strip()
    if not analyst_token:
        raise ValueError("ENTERPRISE_ANALYST_TOKEN is required for the enterprise thread check")
    password = settings.get("COURSE_SMOKE_PASSWORD", "")
    if not password:
        raise ValueError("COURSE_SMOKE_PASSWORD is required for the course login check")
    username = settings.get("COURSE_SMOKE_USERNAME", "").strip()
    if not username:
        try:
            users = json.loads(settings.get("COURSE_RAG_USERS", ""))
        except json.JSONDecodeError:
            users = None
        if isinstance(users, dict) and len(users) == 1:
            username = next(iter(users))
        else:
            raise ValueError("COURSE_SMOKE_USERNAME is required when COURSE_RAG_USERS is not a single user")
    return {"username": username, "password": password, "analyst_token": analyst_token}


def _local_url(settings: Mapping[str, str], name: str, default_port: int) -> str:
    raw = settings.get(name, "").strip()
    return f"http://127.0.0.1:{int(raw) if raw else default_port}"


def _error_detail(response: HttpResponse) -> str:
    if not response.content_type.startswith("application/json"):
        return ""
    try:
        payload = json.loads(response.body.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError):
        return ""
    if not isinstance(payload, dict):
        return ""
    error = payload.get("error")
    if isinstance(error, dict) and isinstance(error.get("code"), str):
        return f" ({error['code'][:DETAIL_LIMIT]})"
    detail = payload.get("detail")
    if isinstance(detail, str):
        return f" ({detail[:DETAIL_LIMIT]})"
    return ""


def run_smoke(settings: Mapping[str, str], *, client_factory: Callable[[str], HttpClient] | None = None) -> dict:
    credentials = resolve_credentials(settings)
    username = credentials["username"]
    password = credentials["password"]
    analyst = {"Authorization": f"Bearer {credentials['analyst_token']}"}
    factory = client_factory or HttpClient
    course_client = factory(_local_url(settings, "COURSE_RELEASE_API_PORT", DEFAULT_COURSE_PORT))
    enterprise_client = factory(_local_url(settings, "ENTERPRISE_RELEASE_API_PORT", DEFAULT_ENTERPRISE_PORT))
    cases: list[dict] = []
    state: dict[str, dict[str, str]] = {}

    def case(name: str, check) -> None:
        started = perf_counter()
        try:
            check()
        except SmokeFailure as error:
            cases.append({"case": name, "status": "failed", "detail": str(error)})
        except Exception as error:
            # Do not echo transport errors or response bodies: they can include URLs or tokens.
            cases.append({"case": name, "status": "failed", "detail": type(error).__name__})
        else:
            cases.append({"case": name, "status": "passed",
                          "elapsed_ms": round((perf_counter() - started) * 1000, 2)})

    def expect(client, method: str, path: str, *, status: int, headers=None, json_body=None) -> HttpResponse:
        response = client.request(method, path, headers=headers, json_body=json_body)
        check_value(response.status == status,
                    f"{method} {path}: expected HTTP {status}, got {response.status}{_error_detail(response)}")
        return response

    def course_login() -> None:
        response = expect(course_client, "POST", "/auth/login",
                          json_body={"username": username, "password": password}, status=200)
        payload = response.json()
        check_value(isinstance(payload, dict), "Course login response is not an object")
        token = payload.get("token")
        check_value(isinstance(token, str) and bool(token), "Course login response did not include a token")
        check_value(str(payload.get("token_type", "bearer")).lower() == "bearer",
                    "Course login response used an unexpected token type")
        user = payload.get("user")
        check_value(isinstance(user, dict) and user.get("username") == username,
                    "Course login response did not match the requested user")
        state["course_headers"] = {"Authorization": f"Bearer {token}"}

    def course_login_wrong_password() -> None:
        wrong_password = secrets.token_urlsafe(24)
        check_value(wrong_password != password, "Wrong-password probe must differ from the real password")
        expect(course_client, "POST", "/auth/login",
               json_body={"username": username, "password": wrong_password}, status=401)

    def course_list_authorized() -> None:
        headers = state.get("course_headers")
        check_value(headers is not None, "Course login did not produce a session token")
        payload = expect(course_client, "GET", "/courses", headers=headers, status=200).json()
        check_value(isinstance(payload, list), "Course list response is not a list")

    def enterprise_threads_authorized() -> None:
        payload = expect(enterprise_client, "GET", "/agent/threads", headers=analyst, status=200).json()
        check_value(isinstance(payload, list), "Enterprise thread list response is not a list")

    def course_token_rejected_by_enterprise() -> None:
        headers = state.get("course_headers")
        check_value(headers is not None, "Course login did not produce a session token")
        expect(enterprise_client, "GET", "/agent/threads", headers=headers, status=401)

    def enterprise_token_rejected_by_course() -> None:
        expect(course_client, "GET", "/courses", headers=analyst, status=401)

    case("course_login_success", course_login)
    case("course_login_wrong_password_rejected", course_login_wrong_password)
    case("course_list_authorized", course_list_authorized)
    case("enterprise_thread_list_authorized", enterprise_threads_authorized)
    case("course_token_rejected_by_enterprise", course_token_rejected_by_enterprise)
    case("enterprise_token_rejected_by_course", enterprise_token_rejected_by_course)

    return {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "ok": bool(cases) and all(item["status"] == "passed" for item in cases),
        "cases": cases,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    try:
        record = run_smoke(load_settings(args.env_file))
    except (OSError, ValueError) as error:
        print(f"auth smoke configuration error: {error}", file=sys.stderr)
        return 2
    if args.output is not None:
        args.output.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    for item in record["cases"]:
        print(item["case"], item["status"], item.get("detail", ""))
    return 0 if record["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
