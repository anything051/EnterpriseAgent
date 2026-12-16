from uuid import uuid4

import pytest

from enterprise_rag.evaluation.schema import Question, Record, Span, load_dataset, load_development_export
from enterprise_rag.evaluation.scoring import aggregate, covers, score


def span(start, end, *, unit="p1"):
    return Span(document="os", unit=unit, start=start, end=end)


def record(group, question, status, **fields):
    return Record(group=group, question=question, status=status, latency_ms=1, **fields)


def test_union_covers_complete_span_but_never_joins_across_units_or_gaps():
    assert covers(span(0, 6), [span(0, 3), span(3, 6)])
    assert not covers(span(0, 6), [span(0, 3), span(4, 6)])
    assert not covers(span(0, 6), [span(0, 3), span(3, 6, unit="p2")])


def test_macro_recall_uses_per_fact_alternative_bundles():
    question = Question(id="one", question="两条事实？", gold_answer="甲，乙。", tags=["fixture"], answerable=True,
                        facts=[
                            {"id":"a","patterns":["甲"],"bundles":[[span(0,6)], [span(1,3,unit="p2")]]},
                            {"id":"b","patterns":["乙"],"bundles":[[span(7,10),span(0,4,unit="p3")]]},
                        ])
    ranked = [{"id":str(i), "span":value, "content":"test"} for i,value in enumerate([
        span(0,3),span(3,6),span(7,10),span(1,2,unit="p3"),span(3,4,unit="p3"),span(0,4,unit="p3"),
    ])]
    result = score(record("A", question, "error", ranked=ranked, error_code="model_error"))
    assert result["recall"] == {"5":0.5, "10":1.0}
    assert result["answer_correct"] is False


def test_scoring_distinguishes_error_refusal_and_zero_denominator():
    q = Question(id="no", question="未知兼容性？", gold_answer="", tags=["unknown"], answerable=False,
                 expected_refusal="no_answer")
    rows = [record("A", q, "error", error_code="chat_timeout"),
            record("B", q, "insufficient_evidence"),
            record("C", q, "insufficient_evidence"),
            record("D", q, "insufficient_evidence")]
    report = aggregate(rows)
    assert report["groups"]["A"]["correct_refusal"]["value"] == 0
    assert report["groups"]["A"]["answer_accuracy"]["value"] is None
    assert report["groups"]["B"]["correct_refusal"]["value"] == 1
    assert report["groups"]["A"]["latency_ms"]["success"]["p95"] is None
    assert report["groups"]["A"]["timeouts"] == 1
    assert report["pairs"]["D-C"]["count"] == 1
    with pytest.raises(ValueError, match="duplicate"):
        aggregate(rows + [rows[0]])


def test_gold_fixture_has_all_splits_and_span_offsets_are_verified():
    dataset = load_dataset("data/course_rag/evaluation/v0.3.0")
    assert len(dataset.questions) == 10
    assert {item.answerable for item in dataset.questions} == {True, False}
    assert len(dataset.documents) >= 4


def test_retrieval_failure_counts_as_a_miss_for_gold_labeled_questions():
    q = Question(id="yes", question="哪条事实？", gold_answer="甲。", tags=["fixture"], answerable=True,
                 facts=[{"id":"a","patterns":["甲"],"bundles":[[span(0,2)]]}])
    failed = record("A", q, "error", error_code="embedding_timeout")
    report = aggregate([failed])
    assert report["groups"]["A"]["recall"]["5"] == {"numerator":0.0,"denominator":1,"value":0.0}


def test_conditional_accuracy_counts_answering_negative_questions_as_wrong():
    positive = Question(id="yes", question="哪条事实？", gold_answer="甲。", tags=["fixture"], answerable=True,
                        facts=[{"id":"a","patterns":["甲"],"bundles":[[span(0,2)]]}])
    negative = Question(id="no", question="未知事实？", gold_answer="", tags=["fixture"], answerable=False,
                        expected_refusal="no_answer")
    answer = {"answer_id":str(uuid4()), "answer_status":"answered","answer":"甲。"}
    rows = [record("A", positive, "answered", answer=answer), record("A", negative, "answered", answer=answer)]
    assert aggregate(rows)["groups"]["A"]["answered_accuracy"]["value"] == 0.5


def test_narrow_quote_does_not_change_bound_citation_support():
    from hashlib import sha256

    content = "NW-170-X 对应助教演示的镜像端口"
    q = Question(id="yes",question="NW-170-X 用途？",gold_answer="镜像端口。",tags=["fixture"],answerable=True,
                 facts=[{"id":"a","patterns":["镜像端口"],"bundles":[[span(0,len(content))]]}])
    answer_id, claim_id, chunk_id = [str(uuid4()) for _ in range(3)]
    answer = {"answer_id":answer_id, "answer_status":"answered", "answer":"镜像端口。",
              "claims":[{"claim_id":claim_id,"text":"镜像端口。"}],
              "citations":[{"citation_id":str(uuid4()),"answer_id":answer_id,"claim_id":claim_id,"evidence_id":chunk_id,
                            "quote_span":{"start":len(content)-4,"end":len(content),"excerpt":"镜像端口"}}],
              "evidence":[{"evidence_id":chunk_id,"scope_id":"a:b","source_id":str(uuid4()),"content":content,
                  "content_hash":sha256(content.encode()).hexdigest(),"locator":{
                      "version_id":str(uuid4()),"unit_id":str(uuid4()),"parser_profile_id":"p1","paragraph_id":"p1",
                      "start":0,"end":len(content),"chunk_id":chunk_id}}]}
    row = record("C", q, "answered", answer=answer, ranked=[{"id":chunk_id,"span":span(0,len(content)),
                                                          "content":content}])
    result = score(row)["counts"]
    assert result["supported"] == 1
    assert result["quote_resolved"] == 1


def test_offline_summarize_rebuilds_identical_files(tmp_path):
    import json

    from enterprise_rag.evaluation.__main__ import summarize

    question = Question(id="no", question="未知兼容性？", gold_answer="", tags=["unknown"], answerable=False,
                        expected_refusal="no_answer")
    config = {"groups":["A","B","C","D"],"question_ids":["no"],"run_id":"unit-fixture",
              "dataset":{"version":"unit"},"git_sha":"fixture"}
    (tmp_path/"config.json").write_text(json.dumps(config))
    (tmp_path/"samples.jsonl").write_text("\n".join(
        record(group, question, "insufficient_evidence").model_dump_json() for group in config["groups"]
    ))
    summarize(tmp_path)
    files = [tmp_path/name for name in ("metrics.json","report.md","failures.md")]
    first = [path.read_bytes() for path in files]
    summarize(tmp_path)
    assert [path.read_bytes() for path in files] == first


def test_expanded_development_set_preserves_old_questions_and_adds_controls():
    old = load_dataset("data/course_rag/evaluation/v0.3.0")
    expanded = load_dataset("data/course_rag/evaluation/v0.4.0")
    assert len(expanded.questions) == 30 and len(expanded.documents) == 10
    assert expanded.questions[:10] == old.questions
    assert {q.split for q in expanded.questions} == {"development"}
    assert sum(q.expected_refusal == "expired" for q in expanded.questions) == 5
    assert sum(q.expected_refusal == "conflict" for q in expanded.questions) == 3
    assert len([q for q in expanded.questions if "historical-control" in q.tags and q.answerable]) == 2


def test_v041_development_loader_never_opens_holdout_or_combined_export(monkeypatch):
    from pathlib import Path

    root = Path("data/course_rag/evaluation/v0.4.1").resolve()
    original = Path.read_bytes
    opened = []

    def guarded_read(path):
        resolved = path.resolve()
        if resolved.is_relative_to(root):
            relative = resolved.relative_to(root).as_posix()
            opened.append(relative)
            if relative in {"holdout.jsonl", "questions.jsonl", "manifest.json", "split_lock.json"}:
                raise AssertionError(f"development loader touched locked or combined input: {relative}")
        return original(path)

    monkeypatch.setattr(Path, "read_bytes", guarded_read)
    dataset = load_development_export(root)
    assert len(dataset.questions) == 120
    assert all(question.split == "development" for question in dataset.questions)
    assert "development.jsonl" in opened
    assert all(not entry.id.startswith("syn_holdout_") for entry in dataset.manifest.documents)
    assert all(path.startswith("corpus/synthetic/development_") for path in opened
               if path.startswith("corpus/synthetic/"))


def test_refusal_reason_and_review_faults_are_scored_independently():
    from enterprise_rag.core.citations import insufficient

    q = Question(id="expired", question="现在规则？", gold_answer="", tags=["expired"], answerable=False,
                 expected_refusal="expired")
    r = Question(id="partial", question="期限和人数？", gold_answer="", tags=["partial"], answerable=False,
                 expected_refusal="partial")
    groups = aggregate([
        record("D", q, "insufficient_evidence", answer=insufficient(uuid4(), "expired_evidence"),
               usage={"semantic": {"calls": 2}}),
        record("D", r, "insufficient_evidence", answer=insufficient(uuid4(), "review_unavailable")),
        record("C", q, "insufficient_evidence", answer=insufficient(uuid4(), "no_draft")),
    ])["groups"]
    assert groups["D"]["correct_refusal"]["value"] == 0.5
    assert groups["D"]["refusal_reason_accuracy"]["value"] == 0.5
    assert groups["D"]["review_unavailable"] == 1
    assert groups["D"]["usage"]["semantic"]["calls"] == 2
    assert groups["D"]["usage"]["semantic"]["input"]["missing"] == 2
    assert groups["C"]["correct_refusal"]["value"] == 1
    assert groups["C"]["refusal_reason_accuracy"]["value"] == 0
    assert groups["C"]["refusal_reason_breakdown"] == {"expired": {"no_answer": 1}}


def test_hybrid_review_checks_question_issue_for_unbound_claims():
    from enterprise_rag.core.citations import Candidate, DocumentLocator
    from enterprise_rag.core.documents import Scope
    from enterprise_rag.core.generation import Draft, DraftClaim, GeneratedDraft
    from enterprise_rag.core.ranking import RetrievalTrace
    from enterprise_rag.core.retrieval import SearchResult
    from enterprise_rag.core.validation import IssueEvidence, JudgmentBatch, QuestionIssue
    from enterprise_rag.evaluation.runner import Source, _evaluate

    scope = Scope("fixture", "course")
    text = "本规则已于 2025 年末废止。"
    document_id, version_id, unit_id = uuid4(), uuid4(), uuid4()
    item = Candidate(evidence_id="E1", scope_id=scope.id, source_id=document_id,
                     source_text=text, content=text,
                     locator=DocumentLocator(version_id=version_id, unit_id=unit_id, chunk_id=uuid4(),
                                             parser_profile_id="fixture", paragraph_id="p1", start=0,
                                             end=len(text)))
    trace = RetrievalTrace(mode="hybrid", strategy="hybrid_reranked")

    class RetrieverFixture:
        def retrieve(self, _scope, _question, _k, *, review_k):
            assert review_k > 0
            return SearchResult([item], [item], trace)

    class ChatFixture:
        version = "fixture:v1"

        def __init__(self):
            self.review_calls = 0

        def generate(self, _question, _candidates):
            return GeneratedDraft(Draft(claims=[DraftClaim(text="无法确定现行规则。", evidence_ids=[])]), 0, 0)

        def review(self, _question, answer, candidates):
            self.review_calls += 1
            assert answer.claims and not answer.citations
            assert candidates == [item]
            return JudgmentBatch(claims=[], coverage="incomplete",
                                 issue=QuestionIssue(kind="expired", evidence=[
                                     IssueEvidence(evidence_id="E1", quote="废止")]))

    question = Question(id="expired", question="现行规则是什么？", gold_answer="", tags=["fixture"],
                        answerable=False, expected_refusal="expired")
    chat = ChatFixture()
    records = {row.group: row for row in _evaluate(
        question, scope, RetrieverFixture(), chat,
        {unit_id: Source("policy.md", document_id, version_id, "p1", text)}, hybrid=True,
    )}
    assert chat.review_calls == 1
    assert records["C"].answer.verification.expired_evidence[0].content == text
    assert records["D"].answer.refusal_reason == "expired_evidence"
