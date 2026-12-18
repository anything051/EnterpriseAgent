"""Real MCP stdio smoke client for the three read-only EnterpriseRAG tools.

The script launches the actual MCP server process, performs the MCP initialize
handshake, lists tools, and calls search_knowledge, read_evidence, and
ask_question. It never substitutes mock data. Missing configuration or service
prerequisites are reported as a checklist and a non-zero exit code.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import select
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from pydantic import ValidationError  # noqa: E402

from enterprise_rag.apps.mcp_server.server import MCPConfig  # noqa: E402
from enterprise_rag.config import Settings  # noqa: E402

EXPECTED_TOOLS = {"search_knowledge", "read_evidence", "ask_question"}


def _validation_issues(error: ValidationError, prefix: str) -> list[tuple[str, str]]:
    issues = []
    for item in error.errors():
        location = ".".join(str(part) for part in item.get("loc", ()))
        name = f"{prefix}{location.upper()}" if location else f"{prefix}configuration"
        issues.append((name, str(item.get("msg", "Invalid configuration."))))
    return issues


def _preflight() -> tuple[Settings, MCPConfig] | None:
    issues: list[tuple[str, str]] = []
    settings = None
    config = None
    try:
        settings = Settings()
    except ValidationError as error:
        issues.extend(_validation_issues(error, "RAG_"))
    except Exception as error:
        issues.append(("RAG configuration", type(error).__name__))
    try:
        config = MCPConfig()
    except ValidationError as error:
        issues.extend(_validation_issues(error, "RAG_MCP_"))
    except Exception as error:
        issues.append(("RAG_MCP configuration", type(error).__name__))

    if settings is not None and config is not None and config.collection_id not in settings.collection_tokens:
        issues.append((
            "RAG_MCP_COLLECTION_ID",
            "must name a collection configured in RAG_COLLECTION_TOKENS",
        ))
    if issues:
        print("[FAIL] MCP smoke preflight: configuration is incomplete or invalid")
        for name, detail in issues:
            print(f"[MISSING] {name}: {detail}")
        return None
    assert settings is not None and config is not None
    return settings, config


class MCPClient:
    def __init__(self):
        self._next_id = 0
        self._stderr = ""
        self._collected = False
        self._process = subprocess.Popen(
            [sys.executable, "-m", "enterprise_rag.apps.mcp_server"],
            cwd=ROOT,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            bufsize=1,
            env=os.environ.copy(),
        )

    def _send(self, payload: dict) -> None:
        if self._process.stdin is None:
            raise RuntimeError("MCP server stdin is unavailable.")
        self._process.stdin.write(json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n")
        self._process.stdin.flush()

    def notify(self, method: str, params: dict | None = None) -> None:
        message: dict = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            message["params"] = params
        self._send(message)

    def request(self, method: str, params: dict | None = None, *, timeout: float = 120) -> dict:
        self._next_id += 1
        request_id = self._next_id
        message: dict = {"jsonrpc": "2.0", "id": request_id, "method": method}
        if params is not None:
            message["params"] = params
        self._send(message)
        try:
            return self._read_response(request_id, timeout)
        except Exception:
            self._stderr = self._collect_stderr()
            raise

    def _read_response(self, request_id: int, timeout: float) -> dict:
        if self._process.stdout is None:
            raise RuntimeError("MCP server stdout is unavailable.")
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(f"Timed out waiting for MCP response to request {request_id}.")
            ready, _, _ = select.select([self._process.stdout], [], [], remaining)
            if not ready:
                raise TimeoutError(f"Timed out waiting for MCP response to request {request_id}.")
            line = self._process.stdout.readline()
            if line == "":
                stderr = self._collect_stderr()
                detail = f"; server stderr: {stderr[-1000:]}" if stderr else ""
                raise RuntimeError(f"MCP server exited before responding to request {request_id}{detail}")
            try:
                message = json.loads(line)
            except json.JSONDecodeError as error:
                raise RuntimeError("MCP server wrote non-JSON data to stdout.") from error
            if isinstance(message, dict) and message.get("id") == request_id:
                return message

    def initialize(self) -> dict:
        response = self.request("initialize", {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "enterprise-rag-smoke", "version": "1.0.0"},
        }, timeout=20)
        if "error" in response:
            raise RuntimeError(f"initialize failed: {response['error']}")
        result = response.get("result")
        if not isinstance(result, dict):
            raise RuntimeError("initialize returned an invalid result.")
        self.notify("notifications/initialized")
        return result

    def list_tools(self) -> list[dict]:
        response = self.request("tools/list", {}, timeout=20)
        if "error" in response:
            raise RuntimeError(f"tools/list failed: {response['error']}")
        result = response.get("result")
        tools = result.get("tools") if isinstance(result, dict) else None
        if not isinstance(tools, list):
            raise RuntimeError("tools/list returned an invalid result.")
        return tools

    def call_tool(self, name: str, arguments: dict, *, timeout: float = 120) -> tuple[dict | None, dict | None]:
        response = self.request("tools/call", {"name": name, "arguments": arguments}, timeout=timeout)
        if "error" in response:
            return None, response["error"]
        result = response.get("result")
        if not isinstance(result, dict):
            return None, {"code": "invalid_result", "message": "tools/call returned an invalid result"}
        if result.get("isError"):
            return None, self._error_from_tool_result(result)
        payload = result.get("structuredContent")
        if not isinstance(payload, dict):
            payload = self._payload_from_content(result)
        if not isinstance(payload, dict):
            return None, {"code": "invalid_result", "message": "tool returned no structured payload"}
        return payload, None

    @staticmethod
    def _payload_from_content(result: dict) -> dict | None:
        content = result.get("content")
        if not isinstance(content, list) or not content:
            return None
        first = content[0]
        if not isinstance(first, dict) or first.get("type") != "text" or not isinstance(first.get("text"), str):
            return None
        try:
            payload = json.loads(first["text"])
        except json.JSONDecodeError:
            return None
        return payload if isinstance(payload, dict) else None

    @classmethod
    def _error_from_tool_result(cls, result: dict) -> dict:
        payload = cls._payload_from_content(result)
        if isinstance(payload, dict) and isinstance(payload.get("error"), dict):
            return payload["error"]
        return {"code": "tool_error", "message": "The tool reported an execution error."}

    def _collect_stderr(self) -> str:
        if self._collected:
            return self._stderr
        self._collected = True
        if self._process.poll() is None:
            self._process.terminate()
        try:
            _, stderr = self._process.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            self._process.kill()
            _, stderr = self._process.communicate()
        self._stderr = (stderr or "").strip()
        return self._stderr

    def close(self) -> None:
        if self._process.stdin is not None and not self._process.stdin.closed:
            self._process.stdin.close()
        try:
            self._process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self._process.terminate()
            try:
                self._process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._process.kill()
                self._process.wait()
        for stream in (self._process.stdout, self._process.stderr):
            if stream is not None and not stream.closed:
                stream.close()


def _print_tool_failure(tool: str, error: dict) -> None:
    code = str(error.get("code", "unknown"))
    message = str(error.get("message", "Tool execution failed."))
    print(f"[FAIL] {tool}: code={code} message={message}")
    missing = {
        "database_unavailable": "PostgreSQL is unavailable or migrations are missing (RAG_DATABASE_URL).",
        "embedding_unavailable": "Embedding provider is unavailable (RAG_EMBEDDING_* / Ollama).",
        "embedding_timeout": "Embedding provider timed out (RAG_EMBEDDING_TIMEOUT).",
        "embedding_revision_mismatch": "Embedding model digest does not match RAG_EMBEDDING_REVISION.",
        "chat_unavailable": "Chat provider is unavailable (RAG_CHAT_* / Ollama).",
        "chat_timeout": "Chat provider timed out (RAG_CHAT_TIMEOUT).",
        "index_profile_conflict": "Configured index profile differs from the collection profile.",
        "not_found": "The collection has no matching source unit or is not seeded.",
    }
    if code in missing:
        print(f"[MISSING] {missing[code]}")


def run_smoke() -> int:
    if _preflight() is None:
        return 2

    client = MCPClient()
    try:
        initialized = client.initialize()
        server_info = initialized.get("serverInfo", {})
        print(
            f"[PASS] initialize protocol={initialized.get('protocolVersion')} "
            f"server={server_info.get('name')}@{server_info.get('version')}",
        )

        tools = client.list_tools()
        names = [tool.get("name") for tool in tools if isinstance(tool, dict)]
        if len(names) != 3 or set(names) != EXPECTED_TOOLS:
            print(f"[FAIL] tools/list expected={sorted(EXPECTED_TOOLS)} actual={names}")
            return 1
        print(f"[PASS] tools/list count={len(names)} names={','.join(names)}")

        query = os.environ.get("RAG_MCP_SMOKE_QUERY", "系统").strip() or "系统"
        search, error = client.call_tool("search_knowledge", {"query": query, "k": 5}, timeout=120)
        if error is not None:
            _print_tool_failure("search_knowledge", error)
            return 1
        assert search is not None
        results = search.get("results")
        if not isinstance(results, list):
            print("[FAIL] search_knowledge returned no results list")
            return 1
        print(f"[PASS] search_knowledge count={len(results)} strategy={search.get('retrieval', {}).get('strategy')}")
        if not results:
            print("[FAIL] read_evidence: search returned no results; set RAG_MCP_SMOKE_QUERY to a covered query")
            return 1

        first = results[0]
        locator = first.get("locator") if isinstance(first, dict) else None
        if not isinstance(locator, dict):
            print("[FAIL] search_knowledge result is missing locator")
            return 1
        evidence, error = client.call_tool("read_evidence", {
            "document_id": first["document_id"],
            "version_id": locator["version_id"],
            "unit_id": locator["unit_id"],
            "start": locator["start"],
            "end": locator["end"],
        }, timeout=60)
        if error is not None:
            _print_tool_failure("read_evidence", error)
            return 1
        assert evidence is not None
        excerpt = evidence.get("excerpt")
        if not isinstance(excerpt, dict) or excerpt.get("text") != first.get("content"):
            print("[FAIL] read_evidence excerpt does not match the searched evidence content")
            return 1
        print(
            f"[PASS] read_evidence document_id={first['document_id']} "
            f"span={excerpt.get('start')}:{excerpt.get('end')} chars={len(excerpt.get('text', ''))}",
        )

        answer, error = client.call_tool("ask_question", {"question": query, "k": 5}, timeout=180)
        if error is not None:
            _print_tool_failure("ask_question", error)
            return 1
        assert answer is not None
        print(
            f"[PASS] ask_question answer_status={answer.get('answer_status')} "
            f"refusal_reason={answer.get('refusal_reason')}",
        )
        print("[PASS] MCP stdio smoke completed: all three tools executed")
        return 0
    except Exception as error:
        detail = f" ({client._stderr[-1000:]})" if client._stderr else ""
        print(f"[FAIL] MCP smoke: {type(error).__name__}: {error}{detail}")
        return 1
    finally:
        client.close()


if __name__ == "__main__":
    raise SystemExit(run_smoke())
