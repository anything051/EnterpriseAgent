"""CourseRAG operator endpoint with real policy/adapters, scripted provider, and in-memory retrieval."""

import json
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from enterprise_rag.adapters.models import ModelChat, OllamaEndpoint
from enterprise_rag.apps.course_rag.api import create_course_app
from enterprise_rag.config import Settings
from enterprise_rag.core.citations import Candidate, DocumentLocator
from enterprise_rag.core.documents import Scope
from enterprise_rag.core.service import RAGService

TOKEN = "course-refusal-fixture-token"
OLD = "2025 年的调试队列限额为 16 个；该规则已于 2025 年末废止。"
FIRST = "本期迟交扣分为 10 分。"
SECOND = "本期迟交扣分为 20 分。"
CURRENT = "现行调试队列限额为 24 个，取代所有往期规则。"
COVERAGE = {"requirements": [{"requirement": "适用数值", "claim_numbers": [1]}]}


def candidate(scope, text):
    return Candidate(evidence_id=uuid4().hex, scope_id=scope.id, source_id=uuid4(),
                     locator=DocumentLocator(version_id=uuid4(), parser_profile_id="fixture",
                                             unit_id=uuid4(), paragraph_id="p1", start=0,
                                             end=len(text), chunk_id=uuid4()),
                     content=text, source_text=text)


def draft(text):
    return {"claims": [{"text": text, "evidence_ids": ["E1"]}]}


def reviewed(text, kind=None, anchors=()):
    return {"claims": [{"number": 1, "status": "supported", "conflict_ids": [],
                        "evidence": [{"evidence_id": "E1", "status": "supported", "quote": text}]}] if text else [],
            "issue": {"kind": kind, "evidence": [{"evidence_id": key, "quote": quote} for key, quote in anchors]}
            if kind else None}


def ask(monkeypatch, responses, texts, question="当前限额是多少？", *, mode="gate"):
    course_id = uuid4()
    scope = Scope("course-fixture", course_id.hex)
    candidates = [candidate(scope, text) for text in texts]
    store = SimpleNamespace(has_ready_documents=lambda scope, profile: True,
                            top_chunks=lambda scope, profile, vector, k: candidates[:k])
    settings = Settings(_env_file=None, app_id=scope.app_id, database_url="postgresql://fixture",
                        collection_tokens={"operator": TOKEN}, chat_provider="ollama", chat_model="fixture",
                        embedding_provider="ollama", embedding_model="fixture",
                        embedding_revision="a"*64, embedding_dimension=1)
    adapter = ModelChat(OllamaEndpoint("http://test.invalid", "fixture", 1))
    calls = []
    response_iter = iter(responses)

    def request(_self, _method, _route, payload):
        calls.append(payload)
        response = next(response_iter)
        if isinstance(response, Exception):
            raise response
        return {"message": {"content": response if isinstance(response, str) else json.dumps(response)},
                "prompt_eval_count": 11, "eval_count": 5}

    monkeypatch.setattr(OllamaEndpoint, "request", request)
    service = RAGService(store, SimpleNamespace(embed_query=lambda text: [1.0]), adapter, settings.index_profile(),
                         judge=adapter, validation_mode=mode)
    app = create_course_app(settings, service, catalog=SimpleNamespace(scope=lambda _id: scope), token=TOKEN)
    with TestClient(app) as client:
        response = client.post(f"/courses/{course_id}/questions", json={"question": question},
                               headers={"Authorization": "Bearer " + TOKEN})
    return response, calls


def test_empty_draft_still_reviews_expiry_and_exposes_source(monkeypatch):
    response, calls = ask(monkeypatch, [{"claims": []}, reviewed(None, "expired", [("E1", OLD)])], [OLD])
    assert response.status_code == 200
    result = response.json()
    assert result["refusal_reason"] == "expired_evidence"
    assert result["claims"] == []
    assert result["verification"]["expired_evidence"][0]["content"] == OLD
    assert json.loads(calls[1]["messages"][1]["content"])["question"] == "当前限额是多少？"
    assert len(calls) == 2  # no coverage call for an empty draft


@pytest.mark.parametrize("evidence_ids", [[], ["invented"]], ids=["no-refs", "unknown-refs"])
@pytest.mark.parametrize("kind,anchors,texts,reason", [
    ("expired", [("E1", OLD)], [OLD], "expired_evidence"),
    ("conflict", [("E1", FIRST), ("E2", SECOND)], [FIRST, SECOND], "contradictory_evidence"),
])
def test_unbound_draft_still_reviews_question_issue(monkeypatch, evidence_ids, kind, anchors, texts, reason):
    unbound = {"claims": [{"text": "尚无法确定适用数值。", "evidence_ids": evidence_ids}]}
    response, calls = ask(monkeypatch, [unbound, reviewed(None, kind, anchors), COVERAGE], texts)
    result = response.json()
    assert response.status_code == 200
    assert result["refusal_reason"] == reason
    assert result["claims"] == result["citations"] == []
    assert result["verification"]["claims"][0]["reason"] == "missing_citation"
    field = "expired_evidence" if kind == "expired" else "conflict_evidence"
    assert [item["content"] for item in result["verification"][field]] == texts
    assert len(calls) == 3
    payload = json.loads(calls[1]["messages"][1]["content"])
    assert payload["claims"] == [{"number": 1, "text": "尚无法确定适用数值。", "cited_ids": []}]


@pytest.mark.parametrize("mode", ["annotate", "gate"])
def test_review_cannot_supply_missing_citations_for_unbound_draft(monkeypatch, mode):
    response, calls = ask(monkeypatch, [{"claims": [{"text": CURRENT, "evidence_ids": []}]},
                                        reviewed(CURRENT), COVERAGE], [CURRENT], mode=mode)
    result = response.json()
    assert response.status_code == 200
    assert result["refusal_reason"] == "missing_citations"
    assert result["claims"] == result["citations"] == []
    assert result["verification"]["claims"][0]["reason"] == "missing_citation"
    assert len(calls) == 3


def test_conflicting_sources_can_have_identical_short_quotes(monkeypatch):
    opposing = "本期迟交扣分不是 10 分，而是 20 分。"
    anchors = [("E1", "10 分"), ("E2", "10 分")]
    response, calls = ask(monkeypatch, [{"claims": []}, reviewed(None, "conflict", anchors)],
                          [FIRST, opposing], "本期迟交扣几分？")
    result = response.json()
    assert response.status_code == 200
    assert result["refusal_reason"] == "contradictory_evidence"
    sources = result["verification"]["conflict_evidence"]
    assert [item["content"] for item in sources] == [FIRST, opposing]
    assert len({item["locator"]["unit_id"] for item in sources}) == 2
    assert len(calls) == 2


def test_conflict_requires_two_distinct_anchored_sources_when_draft_is_empty(monkeypatch):
    for anchors, reason in [([("E1", FIRST), ("E2", SECOND)], "contradictory_evidence"),
                            ([("E1", FIRST), ("E2", "模型编造的短引文")], "no_draft"),
                            ([("E1", FIRST), ("E1", FIRST)], "no_draft")]:
        response, _ = ask(monkeypatch, [{"claims": []}, reviewed(None, "conflict", anchors)],
                          [FIRST, SECOND], "本期迟交扣几分？")
        assert response.status_code == 200
        result = response.json()
        assert result["refusal_reason"] == reason
        assert len(result["verification"]["conflict_evidence"]) == (2 if reason == "contradictory_evidence" else 0)


@pytest.mark.parametrize("selected,other,question", [(CURRENT, OLD, "现行调试队列限额是多少？"),
                                                     (OLD, CURRENT, "2025 年调试队列限额曾是多少？")])
def test_current_and_historical_controls_are_allowed(monkeypatch, selected, other, question):
    response, _ = ask(monkeypatch, [draft(selected), reviewed(selected), COVERAGE], [selected, other], question)
    assert response.status_code == 200
    assert response.json()["answer_status"] == "answered"


def test_fenced_json_and_once_retried_truncation_yield_valid_answer(monkeypatch):
    fenced = "```JSON\n" + json.dumps(reviewed(CURRENT), ensure_ascii=False) + "\n```"
    response, calls = ask(monkeypatch, [draft(CURRENT), '{"claims":', fenced, COVERAGE], [CURRENT])
    assert response.status_code == 200
    assert response.json()["answer_status"] == "answered"
    assert len(calls) == 4
    assert "只返回一个完整" in calls[2]["messages"][0]["content"]


@pytest.mark.parametrize("wrong_phase", ["semantic", "coverage"])
def test_malformed_review_fails_closed_and_is_not_a_normal_refusal(monkeypatch, wrong_phase):
    bad = ['{"claims":', 'some text {"claims": [], "issue": null}']
    responses = [draft(CURRENT), *([reviewed(CURRENT)] if wrong_phase == "coverage" else []), *bad]
    response, calls = ask(monkeypatch, responses, [CURRENT])
    assert response.status_code == 200
    assert len(calls) == len(responses)
    result = response.json()
    assert result["refusal_reason"] == "review_unavailable"
    assert result["verification"]["review_error"] == f"invalid_{wrong_phase}_json"
    assert result["claims"] == []


def test_timeout_keeps_dependency_error_and_is_not_retried_as_json(monkeypatch):
    response, calls = ask(monkeypatch, [draft(CURRENT), httpx.ReadTimeout("fixture timeout")], [CURRENT])
    assert response.status_code == 504
    assert len(calls) == 2


def test_annotate_keeps_bound_draft_even_when_review_json_fails(monkeypatch):
    response, _ = ask(monkeypatch, [draft(CURRENT), "not JSON", "[]"], [CURRENT], mode="annotate")
    result = response.json()
    assert result["answer_status"] == "answered"
    assert result["verification"]["review_error"] == "invalid_semantic_json"
    assert result["citations"][0]["support_status"] == "uncertain"
