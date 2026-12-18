"""Contract tests for the read-only MCP stdio server and its three tools."""

from io import BytesIO
import json
import logging
from uuid import uuid4

import pytest

from enterprise_rag.apps.mcp_server import server as mcp_server
from enterprise_rag.apps.mcp_server.server import (
    MCPConfig,
    MCPServer,
    MCPConfigurationError,
    MCPTools,
    ReadOnlyPostgresStore,
    build_tools,
    serve_stdio,
)
from enterprise_rag.config import Settings
from enterprise_rag.core.citations import Candidate, DocumentLocator
from enterprise_rag.core.documents import DocumentNotFound, Scope, SourceView, text_hash
from enterprise_rag.core.embeddings import IndexProfile
from enterprise_rag.core.generation import Draft, DraftClaim, GeneratedDraft
from enterprise_rag.core.service import RAGService


class FakeEmbedding:
    def embed_documents(self, texts):
        return [[1.0, 0.0] for _ in texts]

    def embed_query(self, _text):
        return [1.0, 0.0]


class FakeChat:
    def __init__(self):
        self.questions = []

    def generate(self, question, candidates):
        self.questions.append(question)
        if "火星" in question or not candidates:
            return GeneratedDraft(Draft(claims=[]))
        return GeneratedDraft(Draft(claims=[DraftClaim(
            text=candidates[0].content,
            evidence_ids=[candidates[0].evidence_id],
        )]))


class FakeStore:
    def __init__(self, candidate, source):
        self.candidate = candidate
        self.source_view = source
        self.source_calls = []

    def has_ready_documents(self, _scope, _profile_id):
        return True

    def top_chunks(self, _scope, _profile_id, _vector, k):
        return [self.candidate][:k]

    def source(self, _scope, document_id, version_id, unit_id):
        self.source_calls.append((document_id, version_id, unit_id))
        if (document_id, version_id, unit_id) == (
            self.source_view.document_id,
            self.source_view.version_id,
            self.source_view.unit_id,
        ):
            return self.source_view
        raise DocumentNotFound()


@pytest.fixture
def rag_fixture():
    scope = Scope("mcp-test", "course")
    document_id, version_id, unit_id, chunk_id = (uuid4() for _ in range(4))
    source_text = "页表保存虚拟页到物理页框的映射。"
    locator = DocumentLocator(
        version_id=version_id,
        parser_profile_id="fixture",
        unit_id=unit_id,
        page=2,
        page_label="2",
        heading_path=["内存"],
        start_line=10,
        end_line=10,
        paragraph_id="p1",
        start=0,
        end=len(source_text),
        chunk_id=chunk_id,
    )
    candidate = Candidate(
        evidence_id=str(chunk_id),
        scope_id=scope.id,
        source_id=document_id,
        locator=locator,
        content=source_text,
        source_text=source_text,
    )
    source = SourceView(
        document_id=document_id,
        version_id=version_id,
        unit_id=unit_id,
        parser_profile_id="fixture",
        source_text=source_text,
        text_sha256=text_hash(source_text),
        page=2,
        page_label="2",
        heading_path=["内存"],
        start_line=10,
        end_line=10,
        paragraphs=[{"id": "p1", "start": 0, "end": len(source_text)}],
    )
    profile = IndexProfile(
        parser_profile_id="fixture",
        chunk_chars=450,
        embedding_provider="ollama",
        embedding_model="fixture-embedding",
        embedding_revision="a" * 64,
        embedding_endpoint="http://127.0.0.1:11434",
        dimension=2,
    )
    store = FakeStore(candidate, source)
    service = RAGService(
        store,
        FakeEmbedding(),
        FakeChat(),
        profile,
        retrieval_mode="vector",
        validation_mode="off",
    )
    return service, scope, candidate, source, store


def _line(payload):
    return (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")


def _request(server, request_id, method, params=None):
    message = {"jsonrpc": "2.0", "id": request_id, "method": method}
    if params is not None:
        message["params"] = params
    return server.handle_message(message)


def test_initialize_and_tools_list_expose_three_schematized_read_only_tools(rag_fixture):
    service, scope, *_ = rag_fixture
    server = MCPServer(MCPTools(service, scope))

    initialized = _request(server, 1, "initialize", {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "pytest", "version": "1.0.0"},
    })
    assert initialized["result"]["protocolVersion"] == "2025-06-18"
    assert initialized["result"]["capabilities"]["tools"] == {"listChanged": False}
    assert initialized["result"]["serverInfo"]["name"] == "enterprise-rag-mcp"

    listed = _request(server, 2, "tools/list", {})
    tools = listed["result"]["tools"]
    assert [tool["name"] for tool in tools] == ["search_knowledge", "read_evidence", "ask_question"]
    assert "ingest" not in {tool["name"] for tool in tools}
    for tool in tools:
        assert tool["description"]
        assert tool["inputSchema"]["type"] == "object"
        assert tool["inputSchema"]["additionalProperties"] is False
        assert tool["annotations"]["readOnlyHint"] is True
        assert tool["annotations"]["destructiveHint"] is False
    search_schema = tools[0]["inputSchema"]
    assert set(search_schema["properties"]) == {"query", "k"}
    assert search_schema["required"] == ["query"]


def test_stdio_round_trip_executes_all_three_tools_and_logs_without_question_text(rag_fixture, caplog):
    service, scope, candidate, source, _store = rag_fixture
    server = MCPServer(MCPTools(service, scope))
    sentinel = "sensitive-question-sentinel"
    messages = b"".join([
        _line({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2025-06-18", "capabilities": {},
            "clientInfo": {"name": "pytest", "version": "1.0.0"},
        }}),
        _line({"jsonrpc": "2.0", "method": "notifications/initialized"}),
        _line({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}),
        _line({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {
            "name": "search_knowledge", "arguments": {"query": "页表记录什么？", "k": 5},
        }}),
        _line({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {
            "name": "read_evidence", "arguments": {
                "document_id": str(source.document_id),
                "version_id": str(source.version_id),
                "unit_id": str(source.unit_id),
                "start": 0,
                "end": len(candidate.content),
            },
        }}),
        _line({"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {
            "name": "ask_question", "arguments": {"question": "页表记录什么？", "k": 5},
        }}),
        _line({"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {
            "name": "ask_question", "arguments": {"question": f"火星 {sentinel}", "k": 5},
        }}),
    ])
    output = BytesIO()
    with caplog.at_level(logging.INFO, logger="enterprise_rag.apps.mcp_server.server"):
        serve_stdio(server, BytesIO(messages), output)

    responses = {
        item["id"]: item
        for item in (json.loads(line) for line in output.getvalue().splitlines())
    }
    assert set(responses) == {1, 2, 3, 4, 5, 6}
    assert responses[2]["result"]["tools"][0]["name"] == "search_knowledge"

    search = responses[3]["result"]
    assert search["isError"] is False
    search_payload = search["structuredContent"]
    assert search_payload["count"] == 1
    assert search_payload["results"][0]["evidence_id"] == candidate.evidence_id
    assert search_payload["results"][0]["content"] == candidate.content
    assert search_payload["retrieval"]["strategy"] == "vector"

    evidence = responses[4]["result"]["structuredContent"]
    assert evidence["source_text"] == source.source_text
    assert evidence["excerpt"] == {"start": 0, "end": len(candidate.content), "text": candidate.content}

    answered = responses[5]["result"]["structuredContent"]
    assert answered["answer_status"] == "answered"
    assert answered["refusal_reason"] is None
    assert answered["citations"][0]["evidence_id"] == candidate.evidence_id

    refused = responses[6]["result"]["structuredContent"]
    assert refused["answer_status"] == "insufficient_evidence"
    assert refused["refusal_reason"] == "no_draft"
    assert refused["evidence"] == []

    assert "mcp_tool_call_end" in caplog.text
    assert "tool=search_knowledge status=ok" in caplog.text
    assert "tool=ask_question status=ok" in caplog.text
    assert sentinel not in caplog.text


def test_invalid_arguments_unknown_tool_and_parse_errors_do_not_echo_input(rag_fixture):
    service, scope, *_ = rag_fixture
    server = MCPServer(MCPTools(service, scope))
    sentinel = "fictional-secret-marker"

    invalid = _request(server, 1, "tools/call", {
        "name": "search_knowledge",
        "arguments": {"query": "", "k": 5, "unexpected": sentinel},
    })
    assert invalid["error"]["code"] == -32602
    assert invalid["error"]["message"] == "Invalid params."
    assert sentinel not in json.dumps(invalid, ensure_ascii=False)
    assert invalid["error"]["data"]["details"]

    unknown = _request(server, 2, "tools/call", {
        "name": "ingest_document", "arguments": {"filename": sentinel},
    })
    assert unknown["error"]["code"] == -32602
    assert unknown["error"]["data"]["details"][0]["type"] == "unknown_tool"
    assert sentinel not in json.dumps(unknown, ensure_ascii=False)

    output = BytesIO()
    serve_stdio(server, BytesIO(b"{not-json\n"), output)
    parse_error = json.loads(output.getvalue())
    assert parse_error["error"]["code"] == -32700
    assert parse_error["id"] is None


def test_read_evidence_rejects_out_of_range_span_and_missing_source(rag_fixture):
    service, scope, _candidate, source, _store = rag_fixture
    server = MCPServer(MCPTools(service, scope))

    invalid_span = _request(server, 1, "tools/call", {
        "name": "read_evidence",
        "arguments": {
            "document_id": str(source.document_id),
            "version_id": str(source.version_id),
            "unit_id": str(source.unit_id),
            "start": 0,
            "end": len(source.source_text) + 1,
        },
    })["result"]
    assert invalid_span["isError"] is True
    assert invalid_span["structuredContent"]["error"]["code"] == "invalid_span"

    missing = _request(server, 2, "tools/call", {
        "name": "read_evidence",
        "arguments": {
            "document_id": str(uuid4()),
            "version_id": str(uuid4()),
            "unit_id": str(uuid4()),
        },
    })["result"]
    assert missing["isError"] is True
    assert missing["structuredContent"]["error"]["code"] == "not_found"

    partial_span = _request(server, 3, "tools/call", {
        "name": "read_evidence",
        "arguments": {
            "document_id": str(source.document_id),
            "version_id": str(source.version_id),
            "unit_id": str(source.unit_id),
            "start": 0,
        },
    })
    assert partial_span["error"]["code"] == -32602


def test_read_only_postgres_store_sets_read_only_transaction_default(monkeypatch):
    captured = {}

    class DummyConnection:
        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

    def fake_connect(dsn, **kwargs):
        captured["dsn"] = dsn
        captured["kwargs"] = kwargs
        return DummyConnection()

    monkeypatch.setattr(mcp_server.psycopg, "connect", fake_connect)
    with ReadOnlyPostgresStore("postgresql://fixture")._connect() as connection:
        assert isinstance(connection, DummyConnection)
    assert captured["dsn"] == "postgresql://fixture"
    assert captured["kwargs"]["options"] == "-c default_transaction_read_only=on"


def test_build_tools_rejects_collection_outside_configured_tokens():
    settings = Settings(
        _env_file=None,
        database_url="postgresql://fixture",
        collection_tokens={"demo": "fixture-only-authorization-token"},
        chat_provider="ollama",
        chat_model="fixture-chat",
        embedding_provider="ollama",
        embedding_model="fixture-embedding",
        embedding_revision="a" * 64,
        embedding_dimension=2,
    )
    config = MCPConfig(_env_file=None, collection_id="other")
    with pytest.raises(MCPConfigurationError):
        build_tools(settings, config)
