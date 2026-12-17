"""Contract checks for the live CourseRAG question and source routes."""

from types import SimpleNamespace
from uuid import uuid4

from fastapi.testclient import TestClient

from enterprise_rag.apps.course_rag.api import create_course_app
from enterprise_rag.config import Settings
from enterprise_rag.core.citations import Answer, Citation, DocumentLocator, Evidence, Claim
from enterprise_rag.core.documents import Scope, SourceView, text_hash


TOKEN = "course-demo-fixture-token-0123456789"


def test_question_exposes_evidence_source_and_refusal_fields():
    course_id = uuid4()
    scope = Scope("course-demo", f"course-{course_id.hex}")
    document_id, version_id, unit_id, chunk_id = (uuid4() for _ in range(4))
    source_text = "页表保存虚拟页到物理页框的映射。"
    locator = DocumentLocator(version_id=version_id, parser_profile_id="fixture",
                              unit_id=unit_id, paragraph_id="p1", start=0,
                              end=len(source_text), chunk_id=chunk_id)
    evidence = Evidence(evidence_id="evidence-1", scope_id=scope.id, source_id=document_id,
                        locator=locator, content=source_text, content_hash=text_hash(source_text))
    claim = Claim(claim_id=uuid4(), text=source_text)
    answer_id = uuid4()
    citation = Citation(citation_id=uuid4(), answer_id=answer_id, claim_id=claim.claim_id,
                        evidence_id=evidence.evidence_id)
    answered = Answer(answer_id=answer_id, answer_status="answered", answer=source_text,
                      claims=[claim], citations=[citation], evidence=[evidence])
    refused = Answer(answer_id=uuid4(), answer_status="insufficient_evidence",
                     answer="现有资料中没有足够的可引用证据回答这个问题。",
                     refusal_reason="no_candidates")

    source = SourceView(document_id=document_id, version_id=version_id, unit_id=unit_id,
                        parser_profile_id="fixture", source_text=source_text,
                        text_sha256=text_hash(source_text), page=None, page_label=None,
                        heading_path=["操作系统"], start_line=1, end_line=1,
                        paragraphs=[{"id": "p1", "start": 0, "end": len(source_text)}])

    class FakeService:
        def __init__(self):
            self.store = SimpleNamespace(source=lambda _scope, _document, _version, _unit: source)

        def ask(self, _scope, question, _k, _request_id):
            return answered if "页表" in question else refused

    settings = Settings(_env_file=None, app_id="course-demo", database_url="postgresql://fixture",
                        collection_tokens={"operator": TOKEN}, chat_provider="ollama",
                        chat_model="fixture", embedding_provider="ollama",
                        embedding_model="fixture", embedding_revision="a" * 64,
                        embedding_dimension=1)
    catalog = SimpleNamespace(scope=lambda _course: scope)
    app = create_course_app(settings, FakeService(), catalog=catalog, token=TOKEN)

    with TestClient(app) as client:
        assert client.post(f"/courses/{course_id}/questions",
                           json={"question": "页表记录什么？"}).status_code == 401
        headers = {"Authorization": f"Bearer {TOKEN}"}
        response = client.post(f"/courses/{course_id}/questions", headers=headers,
                               json={"question": "页表记录什么？"})
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["answer_status"] == "answered"
        assert body["refusal_reason"] is None
        assert body["citations"][0]["evidence_id"] == "evidence-1"
        assert body["evidence"][0]["content"] == source_text
        source_url = (f"/courses/{course_id}/sources/{document_id}/{version_id}/{unit_id}")
        source_response = client.get(source_url, headers=headers)
        assert source_response.status_code == 200, source_response.text
        assert source_response.json()["source_text"] == source_text

        refusal = client.post(f"/courses/{course_id}/questions", headers=headers,
                              json={"question": "火星服务器的资产编号是什么？"})
        assert refusal.status_code == 200, refusal.text
        refusal_body = refusal.json()
        assert refusal_body["answer_status"] == "insufficient_evidence"
        assert refusal_body["refusal_reason"] == "no_candidates"
        assert refusal_body["evidence"] == []

