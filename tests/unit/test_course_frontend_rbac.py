"""CourseRAG login, RBAC isolation, sessions, and streaming contract tests."""

from datetime import datetime, timezone
import json
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
import httpx
import pytest

from enterprise_rag.apps.course_rag.api import CourseSettings, create_course_app
from enterprise_rag.apps.course_rag.auth import (
    UserRecord,
    decode_token,
    hash_password,
    issue_token,
    verify_password,
)
from enterprise_rag.config import Settings
from enterprise_rag.core.citations import (
    Answer,
    Citation,
    Claim,
    DocumentLocator,
    Evidence,
)
from enterprise_rag.core.documents import DocumentNotFound, Scope, SourceView, text_hash


SECRET = "course-rag-test-signing-secret-0123456789"
SOURCE_TEXT = "页表保存虚拟页到物理页框的映射。"
ROOT = Path(__file__).resolve().parents[2]


class FakeCatalog:
    def __init__(self):
        self.courses = {}
        self.materials = {}

    def _course(self, course_id, owner_id=None):
        course = self.courses.get(course_id)
        if course is None or (owner_id is not None and course["owner_id"] != owner_id):
            raise DocumentNotFound()
        return course

    def list_courses(self, owner_id=None):
        return [
            {"id": item["id"], "title": item["title"], "term": item["term"]}
            for item in self.courses.values()
            if owner_id is None or item["owner_id"] == owner_id
        ]

    def create_course(self, data, owner_id=None):
        course_id = uuid4()
        self.courses[course_id] = {"id": course_id, "title": data.title, "term": data.term,
                                   "owner_id": owner_id}
        return {"id": course_id, "title": data.title, "term": data.term}

    def scope(self, course_id, owner_id=None):
        self._course(course_id, owner_id)
        return Scope("course-auth-test", f"course-{course_id.hex}")

    def snapshot(self, course_id, owner_id=None):
        course = self._course(course_id, owner_id)
        return {"course": course, "chapters": [], "points": [], "materials": []}

    def create_chapter(self, course_id, data, owner_id=None):
        self._course(course_id, owner_id)
        return {"id": uuid4(), "title": data.title, "position": data.position, "parent_id": data.parent_id}

    def create_point(self, course_id, data, owner_id=None):
        self._course(course_id, owner_id)
        return {"id": uuid4(), "chapter_id": data.chapter_id, "title": data.title, "notes": data.notes}

    def create_material(self, course_id, data, owner_id=None):
        self._course(course_id, owner_id)
        material_id = uuid4()
        material = {"id": material_id, "chapter_id": data.chapter_id, "point_id": data.point_id,
                    "title": data.title, "format": data.format}
        self.materials[material_id] = material
        return material

    def material(self, course_id, material_id, owner_id=None):
        self._course(course_id, owner_id)
        material = self.materials.get(material_id)
        if material is None:
            raise DocumentNotFound()
        return material

    def revisions(self, course_id, material_id, owner_id=None):
        self.material(course_id, material_id, owner_id)
        return []


class FakeSessionStore:
    def __init__(self):
        self.sessions = {}
        self.messages = {}

    def create(self, owner, course_id, title):
        now = datetime.now(timezone.utc)
        session_id = uuid4()
        self.sessions[session_id] = {
            "session_id": session_id, "course_id": course_id, "title": title,
            "created_at": now, "updated_at": now, "_owner": owner,
        }
        self.messages[session_id] = []
        return {key: value for key, value in self.sessions[session_id].items() if key != "_owner"}

    def list(self, owner, course_id=None):
        return [
            {key: value for key, value in item.items() if key != "_owner"}
            for item in self.sessions.values()
            if item["_owner"] == owner and (course_id is None or item["course_id"] == course_id)
        ]

    def get(self, owner, session_id):
        item = self.sessions.get(session_id)
        if item is None or item["_owner"] != owner:
            raise DocumentNotFound()
        return {
            **{key: value for key, value in item.items() if key != "_owner"},
            "messages": list(self.messages[session_id]),
        }

    def append(self, owner, session_id, role, content, answer=None):
        item = self.sessions.get(session_id)
        if item is None or item["_owner"] != owner:
            raise DocumentNotFound()
        message = {
            "message_id": uuid4(), "role": role, "content": content, "answer": answer,
            "created_at": datetime.now(timezone.utc),
        }
        self.messages[session_id].append(message)
        item["updated_at"] = message["created_at"]
        return message


class FakeService:
    def __init__(self):
        self.document_id = uuid4()
        self.version_id = uuid4()
        self.unit_id = uuid4()
        self.source_view = SourceView(
            document_id=self.document_id, version_id=self.version_id, unit_id=self.unit_id,
            parser_profile_id="fixture", source_text=SOURCE_TEXT, text_sha256=text_hash(SOURCE_TEXT),
            page=None, page_label=None, heading_path=["操作系统"], start_line=1, end_line=1,
            paragraphs=[{"id": "p1", "start": 0, "end": len(SOURCE_TEXT)}],
        )
        self.store = SimpleNamespace(source=self._source)

    def _source(self, _scope, _document_id, _version_id, _unit_id):
        return self.source_view

    def ask(self, scope, question, _k, _request_id):
        if "火星" in question:
            return Answer(answer_id=uuid4(), answer_status="insufficient_evidence",
                          answer="现有资料中没有足够的可引用证据回答这个问题。",
                          refusal_reason="no_candidates")
        locator = DocumentLocator(version_id=self.version_id, parser_profile_id="fixture",
                                  unit_id=self.unit_id, paragraph_id="p1", start=0,
                                  end=len(SOURCE_TEXT), chunk_id=uuid4())
        evidence = Evidence(evidence_id="evidence-1", scope_id=scope.id, source_id=self.document_id,
                            locator=locator, content=SOURCE_TEXT, content_hash=text_hash(SOURCE_TEXT))
        claim = Claim(claim_id=uuid4(), text=SOURCE_TEXT)
        answer_id = uuid4()
        citation = Citation(citation_id=uuid4(), answer_id=answer_id, claim_id=claim.claim_id,
                            evidence_id=evidence.evidence_id, support_status="supported")
        return Answer(answer_id=answer_id, answer_status="answered", answer=SOURCE_TEXT,
                      claims=[claim], citations=[citation], evidence=[evidence])


def make_app(tmp_path):
    users = {
        "admin": UserRecord(role="admin", password_hash=hash_password("admin-password-123")),
        "alice": UserRecord(role="member", password_hash=hash_password("alice-password-123")),
        "bob": UserRecord(role="member", password_hash=hash_password("bob-password-123")),
    }
    settings = Settings(
        _env_file=None, app_id="course-auth-test", database_url="postgresql://fixture",
        collection_tokens={"operator": "fixture-only-authorization-token"},
        chat_provider="ollama", chat_model="fixture", embedding_provider="ollama",
        embedding_model="fixture", embedding_revision="a" * 64, embedding_dimension=1,
    )
    return create_course_app(
        settings, FakeService(), catalog=FakeCatalog(), auth_secret=SECRET, users=users,
        session_store=FakeSessionStore(), evaluation_root=tmp_path,
    )


def login(client, username, password):
    response = client.post("/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.text
    return {"Authorization": "Bearer " + response.json()["token"]}


def parse_sse(text):
    events = []
    event = "message"
    data = []
    for line in text.splitlines():
        if not line:
            if data:
                events.append((event, json.loads("\n".join(data))))
            event, data = "message", []
        elif line.startswith("event:"):
            event = line.removeprefix("event:").strip()
        elif line.startswith("data:"):
            data.append(line.removeprefix("data:").strip())
    return events


def test_password_hashes_and_signed_tokens():
    encoded = hash_password("a real local password")
    assert encoded.startswith("pbkdf2_sha256$")
    assert "a real local password" not in encoded
    assert verify_password("a real local password", encoded)
    assert not verify_password("wrong password", encoded)
    token = issue_token("alice", "member", SECRET, 60, now=1_000)
    assert decode_token(token, SECRET, now=1_059) == ("alice", "member")
    with pytest.raises(ValueError):
        decode_token(token, SECRET, now=1_060)
    with pytest.raises(ValueError):
        decode_token(token + "x", SECRET, now=1_001)


def test_environment_users_are_hashed_json(monkeypatch):
    encoded = hash_password("environment password")
    monkeypatch.setenv("COURSE_RAG_AUTH_SECRET", SECRET)
    monkeypatch.setenv("COURSE_RAG_USERS", json.dumps({
        "admin": {"role": "admin", "password_hash": encoded},
    }))
    settings = CourseSettings(_env_file=None)
    assert settings.users["admin"].role == "admin"
    assert settings.users["admin"].password_hash == encoded


def test_login_rbac_and_session_isolation(tmp_path):
    app = make_app(tmp_path)
    with TestClient(app) as client:
        assert client.get("/auth/config").json() == {"login_required": True, "legacy_token_enabled": False}
        assert client.get("/courses").status_code == 401
        assert client.post("/auth/login", json={"username": "alice", "password": "wrong"}).status_code == 401

        alice = login(client, "alice", "alice-password-123")
        bob = login(client, "bob", "bob-password-123")
        admin = login(client, "admin", "admin-password-123")
        assert client.get("/auth/me", headers=alice).json() == {"username": "alice", "role": "member"}

        course = client.post("/courses", headers=alice, json={"title": "Alice 操作系统", "term": "2026"}).json()
        course_id = course["id"]
        assert client.get("/courses", headers=bob).json() == []
        assert client.get(f"/courses/{course_id}", headers=bob).status_code == 404
        assert client.post(f"/courses/{course_id}/questions", headers=bob,
                           json={"question": "页表记录什么？"}).status_code == 404
        assert client.post("/sessions", headers=bob, json={"course_id": course_id}).status_code == 404
        assert client.get(f"/courses/{course_id}", headers=admin).status_code == 200

        session = client.post("/sessions", headers=alice,
                              json={"course_id": course_id, "title": "Alice 会话"}).json()
        session_id = session["session_id"]
        assert client.get(f"/sessions/{session_id}", headers=bob).status_code == 404
        assert client.get(f"/sessions/{session_id}", headers=admin).status_code == 404
        assert client.get("/sessions", headers=bob).json() == []
        assert client.get("/evaluations", headers=alice).status_code == 403

        answer = client.post(f"/sessions/{session_id}/questions", headers=alice,
                             json={"question": "页表记录什么？"})
        assert answer.status_code == 200, answer.text
        assert answer.json()["citations"][0]["evidence_id"] == "evidence-1"
        detail = client.get(f"/sessions/{session_id}", headers=alice).json()
        assert [item["role"] for item in detail["messages"]] == ["user", "assistant"]
        assert detail["messages"][1]["answer"]["citations"][0]["evidence_id"] == "evidence-1"


def test_streaming_emits_deltas_citations_and_refusal(tmp_path):
    app = make_app(tmp_path)
    with TestClient(app) as client:
        alice = login(client, "alice", "alice-password-123")
        course = client.post("/courses", headers=alice, json={"title": "流式课程", "term": "2026"}).json()
        session = client.post("/sessions", headers=alice,
                              json={"course_id": course["id"], "title": "流式会话"}).json()
        session_id = session["session_id"]

        with client.stream("POST", f"/sessions/{session_id}/questions/stream", headers=alice,
                           json={"question": "页表记录什么？"}) as response:
            assert response.status_code == 200
            assert response.headers["content-type"].startswith("text/event-stream")
            events = parse_sse("".join(response.iter_text()))
        names = [name for name, _ in events]
        assert names[0] == "status"
        assert names.count("delta") >= 2
        assert names[-2:] == ["answer", "done"]
        answer = next(payload for name, payload in events if name == "answer")
        assert "".join(payload["text"] for name, payload in events if name == "delta") == answer["answer"]
        assert answer["citations"][0]["evidence_id"] == "evidence-1"
        assert answer["evidence"][0]["content"] == SOURCE_TEXT

        course_stream = client.post(f"/courses/{course['id']}/questions/stream", headers=alice,
                                    json={"question": "页表记录什么？"})
        assert course_stream.status_code == 200
        assert any(name == "answer" for name, _ in parse_sse(course_stream.text))

        refused = client.post(f"/sessions/{session_id}/questions/stream", headers=alice,
                              json={"question": "火星服务器编号是多少？"})
        assert refused.status_code == 200
        refused_events = parse_sse(refused.text)
        assert any(name == "refusal" and payload["refusal_reason"] == "no_candidates"
                   for name, payload in refused_events)
        refused_answer = next(payload for name, payload in refused_events if name == "answer")
        assert refused_answer["answer_status"] == "insufficient_evidence"
        assert refused_answer["evidence"] == []


def test_streamlit_login_streaming_citations_and_refusal(tmp_path, monkeypatch):
    AppTest = pytest.importorskip("streamlit.testing.v1").AppTest
    endpoint = "http://course-ui.test"
    monkeypatch.setenv("COURSE_RAG_API_URL", endpoint)
    original_request = httpx.Client.request
    original_stream = httpx.Client.stream
    app = make_app(tmp_path)

    with TestClient(app) as client:
        def redirect_request(self, method, url, **kwargs):
            if str(url).startswith(endpoint + "/"):
                return client.request(method, url.removeprefix(endpoint), **kwargs)
            return original_request(self, method, url, **kwargs)

        def redirect_stream(self, method, url, **kwargs):
            if str(url).startswith(endpoint + "/"):
                return client.stream(method, url.removeprefix(endpoint), **kwargs)
            return original_stream(self, method, url, **kwargs)

        monkeypatch.setattr(httpx.Client, "request", redirect_request)
        monkeypatch.setattr(httpx.Client, "stream", redirect_stream)

        ui = AppTest.from_file(str(ROOT / "src/enterprise_rag/apps/course_rag/ui.py")).run()
        next(field for field in ui.text_input if field.label == "用户名").input("alice")
        next(field for field in ui.text_input if field.label == "密码").input("alice-password-123")
        next(button for button in ui.button if button.label == "登录").click().run()
        assert not ui.exception and not ui.error
        assert any("普通成员" in item.value for item in ui.caption)

        next(field for field in ui.text_input if field.label == "课程名称").input("UI 流式课程")
        next(field for field in ui.text_input if field.label == "学期").input("2026")
        next(button for button in ui.button if button.label == "创建课程").click().run()
        assert not ui.exception and not ui.error

        ui.text_area[0].input("页表记录什么？")
        next(button for button in ui.button if button.label == "发送问题").click().run(timeout=15)
        assert not ui.exception and not ui.error
        assert any(SOURCE_TEXT in item.value for item in ui.text)
        assert any(box.label == "打开一条引用" for box in ui.selectbox)

        session_box = next(box for box in ui.selectbox if box.label == "会话")
        session_box.select_index(0).run()
        ui.text_area[0].input("火星服务器编号是多少？")
        next(button for button in ui.button if button.label == "发送问题").click().run(timeout=15)
        assert not ui.exception and not ui.error
        assert any("拒答状态" in item.value for item in ui.warning)


def test_streamlit_legacy_token_mode_still_works(tmp_path, monkeypatch):
    AppTest = pytest.importorskip("streamlit.testing.v1").AppTest
    endpoint = "http://course-legacy-ui.test"
    monkeypatch.setenv("COURSE_RAG_API_URL", endpoint)
    original_request = httpx.Client.request
    settings = Settings(
        _env_file=None, app_id="course-legacy-ui", database_url="postgresql://fixture",
        collection_tokens={"operator": "fixture-only-authorization-token"},
        chat_provider="ollama", chat_model="fixture", embedding_provider="ollama",
        embedding_model="fixture", embedding_revision="a" * 64, embedding_dimension=1,
    )
    app = create_course_app(settings, FakeService(), catalog=FakeCatalog(),
                            token="legacy-course-token-0123456789",
                            session_store=FakeSessionStore(), evaluation_root=tmp_path)

    with TestClient(app) as client:
        def redirect_request(self, method, url, **kwargs):
            if str(url).startswith(endpoint + "/"):
                return client.request(method, url.removeprefix(endpoint), **kwargs)
            return original_request(self, method, url, **kwargs)

        monkeypatch.setattr(httpx.Client, "request", redirect_request)
        ui = AppTest.from_file(str(ROOT / "src/enterprise_rag/apps/course_rag/ui.py")).run()
        assert not ui.text_area and ui.info
        next(field for field in ui.text_input if field.label == "课程令牌").input(
            "legacy-course-token-0123456789"
        ).run()
        next(field for field in ui.text_input if field.label == "课程名称").input("Legacy 课程")
        next(field for field in ui.text_input if field.label == "学期").input("2026")
        next(button for button in ui.button if button.label == "创建课程").click().run()
        ui.text_area[0].input("页表记录什么？")
        next(button for button in ui.button if button.label == "查询课程").click().run()
        assert not ui.exception and not ui.error
        assert any(SOURCE_TEXT in item.value for item in ui.text)
        assert any(box.label == "打开一条引用" for box in ui.selectbox)
