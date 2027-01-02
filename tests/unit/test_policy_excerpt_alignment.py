"""EA-112: policy excerpts align to the cited zero-based half-open unit slice."""

from __future__ import annotations

from uuid import UUID, uuid4

import httpx
import pytest

from enterprise_rag.apps.enterprise_agent import ui as workbench_ui
from enterprise_rag.apps.enterprise_agent.contracts import PolicyEvidence
from enterprise_rag.core.citations import Candidate, DocumentLocator, evidence_from_candidate
from enterprise_rag.core.documents import SourceView, text_hash
from test_source_read_binding import (
    DOC_PATH_A,
    RUN_ID,
    SOURCE_ID,
    THREAD_ID,
    UNIT_ID,
    VERSION_ID,
    _open_threaded,
    _run,
    _source_buttons,
    _source_gets,
)
from test_workbench_evidence import (
    FakeWorkbenchAPI,
    _rendered_text,
    _report as _base_report,
    _select_call,
)

SOURCE_ID_B = "dddddddd-dddd-4ddd-8ddd-dddddddddddd"
VERSION_ID_B = "eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee"
UNIT_ID_B = "ffffffff-ffff-4fff-8fff-ffffffffffff"
DOC_PATH_B = f"/agent/sources/{SOURCE_ID_B}/{VERSION_ID_B}/{UNIT_ID_B}"
RANGE_LABEL = "引用片段位置：字符区间"
_MISSING = object()


def _document_item(
    *,
    source_id: str = SOURCE_ID,
    version_id: str = VERSION_ID,
    unit_id: str = UNIT_ID,
    evidence_id: str = "ev-doc",
    content=_MISSING,
    content_hash=_MISSING,
    start=_MISSING,
    end=_MISSING,
) -> dict:
    locator = {
        "version_id": version_id,
        "unit_id": unit_id,
        "start_line": 1,
        "end_line": 2,
        "heading_path": ["仓库制度"],
    }
    if start is not _MISSING:
        locator["start"] = start
    if end is not _MISSING:
        locator["end"] = end
    document = {"source_id": source_id, "locator": locator}
    if content is not _MISSING:
        document["content"] = content
    if content_hash is not _MISSING:
        document["content_hash"] = content_hash
    return {
        "source_type": "document",
        "evidence_id": evidence_id,
        "snapshot": "qh-2026-06-v1",
        "document": document,
    }


def _aligned_item(
    source_text: str,
    excerpt: str,
    *,
    evidence_id: str = "ev-doc",
    start: int | None = None,
    end: int | None = None,
    content_hash=_MISSING,
    source_id: str = SOURCE_ID,
    version_id: str = VERSION_ID,
    unit_id: str = UNIT_ID,
) -> dict:
    resolved_start = source_text.index(excerpt) if start is None else start
    resolved_end = resolved_start + len(excerpt) if end is None else end
    if content_hash is _MISSING:
        content_hash = text_hash(excerpt)
    return _document_item(
        source_id=source_id,
        version_id=version_id,
        unit_id=unit_id,
        evidence_id=evidence_id,
        content=excerpt,
        content_hash=content_hash,
        start=resolved_start,
        end=resolved_end,
    )


def _doc_report(item: dict, *, task_id: str = RUN_ID) -> dict:
    evidence_id = item["evidence_id"]
    return _base_report(
        task_id=task_id,
        sections=[{
            "title": "仓库制度原文",
            "text": "合成制度正文",
            "evidence_id": evidence_id,
        }],
        evidence=[item],
        audit=[{
            "call_id": f"call-{evidence_id}",
            "tool": "warehouse_policy",
            "status": "ok",
            "code": "ok",
            "elapsed_ms": 1.0,
            "attempt": 1,
            "evidence_id": evidence_id,
        }],
    )


def _source_view_response(
    source_text: str,
    *,
    source_id: str = SOURCE_ID,
    version_id: str = VERSION_ID,
    unit_id: str = UNIT_ID,
) -> httpx.Response:
    view = SourceView(
        document_id=UUID(source_id),
        version_id=UUID(version_id),
        unit_id=UUID(unit_id),
        parser_profile_id="synthetic-parser-profile",
        source_text=source_text,
        text_sha256=text_hash(source_text),
        page=None,
        page_label=None,
        heading_path=[],
        start_line=None,
        end_line=None,
        paragraphs=[],
    )
    return httpx.Response(
        200,
        content=view.model_dump_json().encode("utf-8"),
        headers={"content-type": "application/json"},
    )


def _open(monkeypatch, report: dict, outcomes: list[httpx.Response]):
    fake = FakeWorkbenchAPI(
        threads_enabled=True,
        runs={THREAD_ID: [_run(RUN_ID, report)]},
        source_outcomes=outcomes,
    )
    return _open_threaded(monkeypatch, fake), fake


def _range_caption(start: int, end: int) -> str:
    return (
        f"引用片段位置：字符区间 [{start}, {end})"
        f"（从 0 起、左闭右开），换算为可读第 {start + 1}–{end} 个字符"
    )


def _assert_no_alignment(rendered: str) -> None:
    assert RANGE_LABEL not in rendered
    assert "引用片段（纯文本）：" not in rendered
    assert workbench_ui.SOURCE_EXCERPT_VERIFIED_NOTE not in rendered


def _text_values(app) -> list[str]:
    return [str(element.value) for element in app.text]


def test_verified_source_excerpt_accepts_duplicate_sentence_at_specified_slice():
    source_text = "前言。重复句。中段。重复句。结尾。"
    excerpt = "重复句。"
    first = source_text.index(excerpt)
    second = source_text.index(excerpt, first + 1)
    document = _aligned_item(source_text, excerpt, start=second)["document"]

    assert workbench_ui._verified_source_excerpt(source_text, document) == (
        second,
        second + len(excerpt),
        excerpt,
    )
    assert second != first

    first_document = _aligned_item(source_text, excerpt, start=first)["document"]
    assert workbench_ui._verified_source_excerpt(source_text, first_document) == (
        first,
        first + len(excerpt),
        excerpt,
    )


def test_verified_source_excerpt_rejects_bool_non_integer_out_of_range_inverted_and_empty():
    source_text = "甲   乙丙丁"
    content = "乙丙"
    start = source_text.index(content)
    end = start + len(content)
    good = _aligned_item(source_text, content)["document"]
    assert workbench_ui._verified_source_excerpt(source_text, good) is not None

    bad_documents = [
        {**good, "locator": {**good["locator"], "start": True}},
        {**good, "locator": {**good["locator"], "end": False}},
        {**good, "locator": {**good["locator"], "start": float(start)}},
        {**good, "locator": {**good["locator"], "end": str(end)}},
        {**good, "locator": {**good["locator"], "start": -1}},
        {**good, "locator": {**good["locator"], "end": len(source_text) + 1}},
        {**good, "locator": {**good["locator"], "start": end, "end": end}},
        {**good, "locator": {**good["locator"], "start": end, "end": start}},
        {**good, "content": ""},
        {**good, "content": "   "},
        {**good, "content": ["乙丙"]},
        {**good, "content_hash": 123},
        {**good, "content_hash": text_hash("其他片段")},
        {**good, "content_hash": text_hash(source_text)},
        {"source_id": SOURCE_ID, "locator": good["locator"]},
        {"source_id": SOURCE_ID, "locator": None, "content": content, "content_hash": text_hash(content)},
        None,
    ]
    for document in bad_documents:
        assert workbench_ui._verified_source_excerpt(source_text, document) is None


def test_verified_source_excerpt_requires_excerpt_digest_not_unit_digest():
    source_text = "第一条：盘点差异登记。第二条：复核。"
    excerpt = "第一条：盘点差异登记。"
    assert text_hash(source_text) != text_hash(excerpt)

    wrong = _aligned_item(source_text, excerpt, content_hash=text_hash(source_text))
    assert workbench_ui._verified_source_excerpt(source_text, wrong["document"]) is None

    right = _aligned_item(source_text, excerpt)
    assert workbench_ui._verified_source_excerpt(source_text, right["document"]) == (
        0,
        len(excerpt),
        excerpt,
    )


def test_verified_source_excerpt_does_not_search_when_slice_mismatches():
    source_text = "第一条：甲。\n第二条：乙。"
    item = _document_item(
        content="第二条：乙。",
        content_hash=text_hash("第二条：乙。"),
        start=0,
        end=len("第一条：甲。"),
    )
    assert workbench_ui._verified_source_excerpt(source_text, item["document"]) is None


def test_policy_evidence_real_contract_excerpt_alignment():
    source_text = "仓库制度\n第一条：盘点差异须在 24 小时内登记。\n第二条：café 复核。"
    excerpt = "第一条：盘点差异须在 24 小时内登记。"
    start = source_text.index(excerpt)
    end = start + len(excerpt)
    source_id, version_id, unit_id = (uuid4() for _ in range(3))
    chunk_id = uuid4()
    locator = DocumentLocator(
        version_id=version_id,
        parser_profile_id="synthetic-parser-profile",
        unit_id=unit_id,
        page=None,
        page_label=None,
        heading_path=["仓库制度"],
        start_line=1,
        end_line=2,
        paragraph_id="p-1",
        start=start,
        end=end,
        chunk_id=chunk_id,
    )
    candidate = Candidate(
        evidence_id="ev-real",
        scope_id="scope-demo",
        source_id=source_id,
        locator=locator,
        content=excerpt,
        source_text=source_text,
    )
    evidence = evidence_from_candidate(candidate)
    item = PolicyEvidence(evidence_id="ev-real", document=evidence).model_dump(mode="json")

    assert item["source_type"] == "document"
    assert item["document"]["content"] == excerpt
    assert item["document"]["content_hash"] == text_hash(excerpt)
    assert item["document"]["content_hash"] != text_hash(source_text)
    assert item["document"]["locator"]["start"] == start
    assert item["document"]["locator"]["end"] == end
    assert workbench_ui._verified_source_excerpt(source_text, item["document"]) == (
        start,
        end,
        excerpt,
    )


def test_apptest_excerpt_displayed_in_section_and_call_with_chinese_multiline_non_ascii(monkeypatch):
    source_text = (
        "仓库盘点制度\n"
        "第一条：发现差异须登记（¥12,000）。\n"
        "第二条：值班人员复核 — café。\n"
        "第三条：同一句重复。\n"
        "第四条：同一句重复。"
    )
    excerpt = "第二条：值班人员复核 — café。"
    start = source_text.index(excerpt)
    end = start + len(excerpt)
    report = _doc_report(_aligned_item(source_text, excerpt))
    app, fake = _open(monkeypatch, report, [
        _source_view_response(source_text),
        _source_view_response(source_text),
    ])

    _source_buttons(app)[0].click().run()
    assert not app.exception and not app.error
    assert _source_gets(fake) == [("GET", DOC_PATH_A)]
    rendered = _rendered_text(app)
    assert source_text in rendered
    assert excerpt in rendered
    assert _range_caption(start, end) in rendered
    assert "引用片段（纯文本）：" in rendered
    assert workbench_ui.SOURCE_EXCERPT_VERIFIED_NOTE in rendered
    assert workbench_ui.SOURCE_EXCERPT_UNAVAILABLE_MESSAGE not in rendered
    assert workbench_ui.SOURCE_RESPONSE_UNVERIFIED_MESSAGE not in rendered
    assert "不代表来源真实性或业务结论已获支持" in rendered

    _source_buttons(app)[1].click().run()
    assert not app.exception and not app.error
    assert _source_gets(fake) == [("GET", DOC_PATH_A), ("GET", DOC_PATH_A)]
    rendered = _rendered_text(app)
    assert source_text in rendered
    assert _range_caption(start, end) in rendered
    assert rendered.count(RANGE_LABEL) == 1

    app.run()
    assert not app.exception and not app.error
    assert _source_gets(fake) == [("GET", DOC_PATH_A), ("GET", DOC_PATH_A)]
    rendered = _rendered_text(app)
    assert source_text not in rendered
    assert RANGE_LABEL not in rendered
    assert workbench_ui.SOURCE_EXCERPT_VERIFIED_NOTE not in rendered


def test_apptest_duplicate_sentence_locates_only_specified_occurrence(monkeypatch):
    source_text = "前言。重复句。中段。重复句。结尾。"
    excerpt = "重复句。"
    first = source_text.index(excerpt)
    second = source_text.index(excerpt, first + 1)
    item = _aligned_item(source_text, excerpt, start=second)
    app, fake = _open(monkeypatch, _doc_report(item), [_source_view_response(source_text)])

    _source_buttons(app)[0].click().run()
    assert not app.exception and not app.error
    assert _source_gets(fake) == [("GET", DOC_PATH_A)]
    rendered = _rendered_text(app)
    assert source_text in rendered
    assert _range_caption(second, second + len(excerpt)) in rendered
    assert _range_caption(first, first + len(excerpt)) not in rendered
    assert workbench_ui.SOURCE_EXCERPT_VERIFIED_NOTE in rendered


def test_apptest_unit_digest_ok_but_excerpt_misaligned_keeps_full_unit_without_excerpt(monkeypatch):
    source_text = "第一条：甲。\n第二条：乙。\n第三条：丙。"
    excerpt = "第三条：丙。"
    item = _document_item(
        content=excerpt,
        content_hash=text_hash(excerpt),
        start=0,
        end=len("第一条：甲。"),
    )
    app, fake = _open(monkeypatch, _doc_report(item), [_source_view_response(source_text)])

    _source_buttons(app)[0].click().run()
    assert not app.exception and not app.error
    assert _source_gets(fake) == [("GET", DOC_PATH_A)]
    rendered = _rendered_text(app)
    assert source_text in rendered
    assert workbench_ui.SOURCE_EXCERPT_UNAVAILABLE_MESSAGE in rendered
    assert workbench_ui.SOURCE_RESPONSE_UNVERIFIED_MESSAGE not in rendered
    _assert_no_alignment(rendered)


def test_apptest_excerpt_digest_wrong_keeps_full_unit_without_excerpt(monkeypatch):
    source_text = "第一条：甲。\n第二条：乙。"
    excerpt = "第二条：乙。"
    item = _aligned_item(source_text, excerpt, content_hash=text_hash("其他片段"))
    app, fake = _open(monkeypatch, _doc_report(item), [_source_view_response(source_text)])

    _source_buttons(app)[0].click().run()
    assert not app.exception and not app.error
    assert _source_gets(fake) == [("GET", DOC_PATH_A)]
    rendered = _rendered_text(app)
    assert source_text in rendered
    assert workbench_ui.SOURCE_EXCERPT_UNAVAILABLE_MESSAGE in rendered
    assert workbench_ui.SOURCE_RESPONSE_UNVERIFIED_MESSAGE not in rendered
    _assert_no_alignment(rendered)


def test_apptest_unit_verification_failure_still_hides_body_and_excerpt(monkeypatch):
    source_text = "第一条：甲。\n第二条：乙。"
    excerpt = "第一条：甲。"
    item = _aligned_item(source_text, excerpt)
    bad_reply = _source_view_response(source_text)
    payload = bad_reply.json()
    payload["text_sha256"] = "0" * 64
    app, fake = _open(monkeypatch, _doc_report(item), [httpx.Response(200, json=payload)])

    _source_buttons(app)[0].click().run()
    assert not app.exception and not app.error
    assert _source_gets(fake) == [("GET", DOC_PATH_A)]
    rendered = _rendered_text(app)
    assert workbench_ui.SOURCE_RESPONSE_UNVERIFIED_MESSAGE in rendered
    assert source_text not in rendered
    assert workbench_ui.SOURCE_EXCERPT_UNAVAILABLE_MESSAGE not in rendered
    _assert_no_alignment(rendered)


@pytest.mark.parametrize("case", [
    "bool-start",
    "bool-end",
    "float-start",
    "str-end",
    "negative-start",
    "out-of-range",
    "empty-range",
    "inverted-range",
    "empty-content",
    "whitespace-content",
    "missing-content",
    "missing-content-hash",
    "missing-range",
    "bad-content-hash-type",
    "slice-mismatch",
])
def test_apptest_abnormal_range_and_old_record_missing_fields(monkeypatch, case):
    source_text = "第一条：甲。\n第二条：乙。\n第三条：丙。"
    excerpt = "第二条：乙。"
    start = source_text.index(excerpt)
    end = start + len(excerpt)
    item = _aligned_item(source_text, excerpt)
    document = item["document"]
    if case == "bool-start":
        document["locator"]["start"] = True
    elif case == "bool-end":
        document["locator"]["end"] = False
    elif case == "float-start":
        document["locator"]["start"] = float(start)
    elif case == "str-end":
        document["locator"]["end"] = str(end)
    elif case == "negative-start":
        document["locator"]["start"] = -1
    elif case == "out-of-range":
        document["locator"]["end"] = len(source_text) + 1
    elif case == "empty-range":
        document["locator"]["start"] = end
        document["locator"]["end"] = end
    elif case == "inverted-range":
        document["locator"]["start"] = end
        document["locator"]["end"] = start
    elif case == "empty-content":
        document["content"] = ""
        document["content_hash"] = text_hash("")
    elif case == "whitespace-content":
        document["content"] = "   "
        document["content_hash"] = text_hash("   ")
        document["locator"]["start"] = 0
        document["locator"]["end"] = 3
    elif case == "missing-content":
        document.pop("content")
    elif case == "missing-content-hash":
        document.pop("content_hash")
    elif case == "missing-range":
        document["locator"].pop("start")
        document["locator"].pop("end")
    elif case == "bad-content-hash-type":
        document["content_hash"] = 123
    elif case == "slice-mismatch":
        document["content"] = "第三条：丙。"
        document["content_hash"] = text_hash("第三条：丙。")
        document["locator"]["start"] = start
        document["locator"]["end"] = end

    app, fake = _open(monkeypatch, _doc_report(item), [_source_view_response(source_text)])
    _source_buttons(app)[0].click().run()
    assert not app.exception and not app.error
    assert _source_gets(fake) == [("GET", DOC_PATH_A)]
    rendered = _rendered_text(app)
    assert source_text in rendered
    assert workbench_ui.SOURCE_EXCERPT_UNAVAILABLE_MESSAGE in rendered
    assert workbench_ui.SOURCE_RESPONSE_UNVERIFIED_MESSAGE not in rendered
    _assert_no_alignment(rendered)
    for internal in (SOURCE_ID, VERSION_ID, UNIT_ID):
        assert internal not in rendered


def test_apptest_real_evidence_source_view_contract(monkeypatch):
    source_text = "仓库制度\n第一条：盘点差异须在 24 小时内登记（¥12,000）。\n第二条：值班人员复核 — café。"
    excerpt = "第一条：盘点差异须在 24 小时内登记（¥12,000）。"
    start = source_text.index(excerpt)
    end = start + len(excerpt)
    locator = DocumentLocator(
        version_id=UUID(VERSION_ID),
        parser_profile_id="synthetic-parser-profile",
        unit_id=UUID(UNIT_ID),
        page=2,
        page_label="P2",
        heading_path=["仓库制度"],
        start_line=1,
        end_line=2,
        paragraph_id="p-1",
        start=start,
        end=end,
        chunk_id=UUID("99999999-9999-4999-8999-999999999999"),
    )
    candidate = Candidate(
        evidence_id="ev-real",
        scope_id="scope-demo",
        source_id=UUID(SOURCE_ID),
        locator=locator,
        content=excerpt,
        source_text=source_text,
    )
    evidence = evidence_from_candidate(candidate)
    item = PolicyEvidence(evidence_id="ev-real", document=evidence).model_dump(mode="json")
    app, fake = _open(
        monkeypatch,
        _doc_report(item),
        [_source_view_response(source_text)],
    )

    _source_buttons(app)[0].click().run()
    assert not app.exception and not app.error
    assert _source_gets(fake) == [("GET", DOC_PATH_A)]
    rendered = _rendered_text(app)
    assert source_text in rendered
    assert excerpt in rendered
    assert _range_caption(start, end) in rendered
    assert workbench_ui.SOURCE_EXCERPT_VERIFIED_NOTE in rendered
    assert workbench_ui.SOURCE_EXCERPT_UNAVAILABLE_MESSAGE not in rendered
    for internal in (SOURCE_ID, VERSION_ID, UNIT_ID):
        assert internal not in rendered


def test_apptest_duplicate_display_and_switch_do_not_leave_excerpt_residue(monkeypatch):
    source_a = "制度甲\n第一条：甲制度引用片段。\n结尾甲。"
    excerpt_a = "第一条：甲制度引用片段。"
    start_a = source_a.index(excerpt_a)
    end_a = start_a + len(excerpt_a)
    source_b = "制度乙补充说明\n第一条：乙制度引用片段较长一些。\n结尾乙。"
    excerpt_b = "第一条：乙制度引用片段较长一些。"
    start_b = source_b.index(excerpt_b)
    end_b = start_b + len(excerpt_b)
    assert (start_a, end_a) != (start_b, end_b)
    assert excerpt_a not in source_b
    assert excerpt_b not in source_a
    item_a = _aligned_item(
        source_a, excerpt_a, evidence_id="ev-doc-a",
        source_id=SOURCE_ID, version_id=VERSION_ID, unit_id=UNIT_ID,
    )
    item_b = _aligned_item(
        source_b, excerpt_b, evidence_id="ev-doc-b",
        source_id=SOURCE_ID_B, version_id=VERSION_ID_B, unit_id=UNIT_ID_B,
    )
    report = _base_report(
        task_id=RUN_ID,
        sections=[
            {"title": "制度甲", "text": "制度甲正文", "evidence_id": "ev-doc-a"},
            {"title": "制度乙", "text": "制度乙正文", "evidence_id": "ev-doc-b"},
        ],
        evidence=[item_a, item_b],
        audit=[
            {
                "call_id": "call-a", "tool": "warehouse_policy", "status": "ok",
                "code": "ok", "elapsed_ms": 1.0, "attempt": 1, "evidence_id": "ev-doc-a",
            },
            {
                "call_id": "call-b", "tool": "warehouse_policy", "status": "ok",
                "code": "ok", "elapsed_ms": 1.0, "attempt": 1, "evidence_id": "ev-doc-b",
            },
        ],
    )
    app, fake = _open(monkeypatch, report, [
        _source_view_response(source_a),
        _source_view_response(
            source_b,
            source_id=SOURCE_ID_B,
            version_id=VERSION_ID_B,
            unit_id=UNIT_ID_B,
        ),
        _source_view_response(source_a),
    ])
    assert _source_gets(fake) == []
    assert len(_source_buttons(app)) == 3

    _source_buttons(app)[0].click().run()
    assert not app.exception and not app.error
    assert _source_gets(fake) == [("GET", DOC_PATH_A)]
    rendered = _rendered_text(app)
    texts = _text_values(app)
    assert source_a in rendered
    assert source_a in texts
    assert excerpt_a in texts
    assert texts.count(source_a) == 1
    assert texts.count(excerpt_a) == 1
    assert source_b not in rendered
    assert excerpt_b not in rendered
    assert excerpt_b not in texts
    assert _range_caption(start_a, end_a) in rendered
    assert _range_caption(start_b, end_b) not in rendered
    assert rendered.count(RANGE_LABEL) == 1
    assert rendered.count("引用片段（纯文本）：") == 1
    assert workbench_ui.SOURCE_EXCERPT_VERIFIED_NOTE in rendered

    _source_buttons(app)[1].click().run()
    assert not app.exception and not app.error
    assert _source_gets(fake) == [("GET", DOC_PATH_A), ("GET", DOC_PATH_B)]
    rendered = _rendered_text(app)
    texts = _text_values(app)
    assert source_b in rendered
    assert source_b in texts
    assert excerpt_b in texts
    assert texts.count(source_b) == 1
    assert texts.count(excerpt_b) == 1
    assert source_a not in rendered
    assert excerpt_a not in rendered
    assert excerpt_a not in texts
    assert _range_caption(start_b, end_b) in rendered
    assert _range_caption(start_a, end_a) not in rendered
    assert rendered.count(RANGE_LABEL) == 1
    assert rendered.count("引用片段（纯文本）：") == 1
    assert workbench_ui.SOURCE_EXCERPT_VERIFIED_NOTE in rendered

    _select_call(app, 1)
    assert not app.exception and not app.error
    assert _source_gets(fake) == [("GET", DOC_PATH_A), ("GET", DOC_PATH_B)]
    rendered = _rendered_text(app)
    texts = _text_values(app)
    assert source_a not in rendered
    assert source_b not in rendered
    assert excerpt_a not in texts
    assert excerpt_b not in texts
    assert RANGE_LABEL not in rendered
    assert workbench_ui.SOURCE_EXCERPT_VERIFIED_NOTE not in rendered

    _source_buttons(app)[0].click().run()
    assert not app.exception and not app.error
    assert _source_gets(fake) == [("GET", DOC_PATH_A), ("GET", DOC_PATH_B), ("GET", DOC_PATH_A)]
    rendered = _rendered_text(app)
    texts = _text_values(app)
    assert source_a in rendered
    assert source_a in texts
    assert excerpt_a in texts
    assert texts.count(source_a) == 1
    assert texts.count(excerpt_a) == 1
    assert source_b not in rendered
    assert excerpt_b not in rendered
    assert excerpt_b not in texts
    assert _range_caption(start_a, end_a) in rendered
    assert _range_caption(start_b, end_b) not in rendered
    assert rendered.count(RANGE_LABEL) == 1
    assert rendered.count("引用片段（纯文本）：") == 1
    assert workbench_ui.SOURCE_EXCERPT_VERIFIED_NOTE in rendered

    app.run()
    assert not app.exception and not app.error
    assert _source_gets(fake) == [("GET", DOC_PATH_A), ("GET", DOC_PATH_B), ("GET", DOC_PATH_A)]
    rendered = _rendered_text(app)
    texts = _text_values(app)
    assert source_a not in rendered
    assert source_b not in rendered
    assert excerpt_a not in texts
    assert excerpt_b not in texts
    assert RANGE_LABEL not in rendered
    assert workbench_ui.SOURCE_EXCERPT_VERIFIED_NOTE not in rendered
