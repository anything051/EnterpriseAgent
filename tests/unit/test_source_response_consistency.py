"""EA-111F: source responses must match the requested UUID locators and full-unit digest."""

from __future__ import annotations

import json
from hashlib import sha256
from uuid import UUID, uuid4

import httpx
import pytest

from enterprise_rag.apps.enterprise_agent import ui as workbench_ui
from enterprise_rag.core.documents import SourceView, text_hash
from test_source_read_binding import (
    DOC_PATH_A,
    RUN_ID,
    SOURCE_ID,
    THREAD_ID,
    UNIT_ID,
    VERSION_ID,
    _document_evidence,
    _open_threaded,
    _report,
    _run,
    _source_buttons,
    _source_gets,
)
from test_workbench_evidence import (
    FakeWorkbenchAPI,
    _rendered_text,
    _source_response,
)

MISMATCH_IDS = {
    "document_id": "77777777-7777-4777-8777-777777777777",
    "version_id": "88888888-8888-4888-8888-888888888888",
    "unit_id": "99999999-9999-4999-8999-999999999999",
}


def _reply(source_text: str, *, source_id: str = SOURCE_ID,
           version_id: str = VERSION_ID, unit_id: str = UNIT_ID) -> dict:
    return _source_response(
        source_text, source_id=source_id, version_id=version_id, unit_id=unit_id,
    )


def _source_view_response(source_text: str, *, source_id: str = SOURCE_ID,
                          version_id: str = VERSION_ID, unit_id: str = UNIT_ID) -> httpx.Response:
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


def _open_with_outcomes(monkeypatch, outcomes: list):
    fake = FakeWorkbenchAPI(
        threads_enabled=True,
        runs={THREAD_ID: [_run(RUN_ID, _report())]},
        source_outcomes=outcomes,
    )
    return _open_threaded(monkeypatch, fake), fake


def test_source_response_consistency_accepts_chinese_multiline_in_section_and_call(monkeypatch):
    multiline = "仓库盘点制度\n第一条：发现差异须登记。\n第二条：值班人员复核。"
    app, fake = _open_with_outcomes(monkeypatch, [
        _source_view_response(multiline),
        _source_view_response(multiline),
    ])

    _source_buttons(app)[0].click().run()
    assert not app.exception and not app.error
    assert _source_gets(fake) == [("GET", DOC_PATH_A)]
    rendered = _rendered_text(app)
    assert multiline in rendered
    assert workbench_ui.SOURCE_RESPONSE_UNVERIFIED_MESSAGE not in rendered

    _source_buttons(app)[1].click().run()
    assert not app.exception and not app.error
    assert _source_gets(fake) == [("GET", DOC_PATH_A), ("GET", DOC_PATH_A)]
    assert multiline in _rendered_text(app)

    app.run()
    assert not app.exception and not app.error
    assert _source_gets(fake) == [("GET", DOC_PATH_A), ("GET", DOC_PATH_A)]
    assert multiline not in _rendered_text(app)


def test_source_response_consistency_accepts_real_uuid_representation():
    source_id, version_id, unit_id = (str(uuid4()) for _ in range(3))
    source_text = "UUID 合成原文\n第二行。"
    reply = _reply(
        source_text, source_id=source_id, version_id=version_id, unit_id=unit_id,
    )
    assert workbench_ui._verified_source_text(
        reply,
        source_id=source_id.upper(),
        version_id=version_id,
        unit_id=unit_id,
    ) == source_text


def test_source_response_consistency_rejects_same_value_non_uuid_strings():
    source_id = "doc-source-a"
    version_id = "doc-version-a"
    unit_id = "doc-unit-a"
    source_text = "同值非法字符串原文"
    reply = _reply(source_text, source_id=source_id, version_id=version_id, unit_id=unit_id)
    assert workbench_ui._verified_source_text(
        reply, source_id=source_id, version_id=version_id, unit_id=unit_id,
    ) is None


def test_source_response_consistency_rejects_same_value_non_uuid_strings_in_ui(monkeypatch):
    source_id = "doc-source-a"
    version_id = "doc-version-a"
    unit_id = "doc-unit-a"
    leaked = "同值非法字符串泄漏原文"
    document = _document_evidence(
        source_id=source_id, version_id=version_id, unit_id=unit_id,
    )
    reply = _reply(
        leaked, source_id=source_id, version_id=version_id, unit_id=unit_id,
    )
    path = f"/agent/sources/{source_id}/{version_id}/{unit_id}"
    fake = FakeWorkbenchAPI(
        threads_enabled=True,
        runs={THREAD_ID: [_run(RUN_ID, _report(document))]},
        source_outcomes=[httpx.Response(200, json=reply)],
    )
    app = _open_threaded(monkeypatch, fake)

    _source_buttons(app)[0].click().run()
    assert not app.exception and not app.error
    assert _source_gets(fake) == [("GET", path)]
    rendered = _rendered_text(app)
    assert workbench_ui.SOURCE_RESPONSE_UNVERIFIED_MESSAGE in rendered
    assert leaked not in rendered

    app.run()
    assert not app.exception and not app.error
    assert _source_gets(fake) == [("GET", path)]


@pytest.mark.parametrize("field", ["document_id", "version_id", "unit_id"])
def test_source_response_consistency_rejects_each_locator_mismatch(monkeypatch, field):
    leaked = f"错配泄漏原文-{field}"
    reply = _reply(leaked)
    reply[field] = MISMATCH_IDS[field]
    app, fake = _open_with_outcomes(monkeypatch, [httpx.Response(200, json=reply)])

    _source_buttons(app)[0].click().run()
    assert not app.exception and not app.error
    assert _source_gets(fake) == [("GET", DOC_PATH_A)]
    rendered = _rendered_text(app)
    assert workbench_ui.SOURCE_RESPONSE_UNVERIFIED_MESSAGE in rendered
    assert leaked not in rendered
    for internal in (SOURCE_ID, VERSION_ID, UNIT_ID, reply["text_sha256"]):
        assert internal not in rendered

    app.run()
    assert not app.exception and not app.error
    assert _source_gets(fake) == [("GET", DOC_PATH_A)]


def test_source_response_consistency_rejects_mismatch_in_call_area(monkeypatch):
    leaked = "调用区错配泄漏原文"
    reply = _reply(leaked, version_id=MISMATCH_IDS["version_id"])
    app, fake = _open_with_outcomes(monkeypatch, [httpx.Response(200, json=reply)])

    _source_buttons(app)[1].click().run()
    assert not app.exception and not app.error
    assert _source_gets(fake) == [("GET", DOC_PATH_A)]
    rendered = _rendered_text(app)
    assert workbench_ui.SOURCE_RESPONSE_UNVERIFIED_MESSAGE in rendered
    assert leaked not in rendered


@pytest.mark.parametrize("case", [
    "missing-document-id",
    "missing-version-id",
    "missing-unit-id",
    "missing-source-text",
    "missing-text-sha256",
    "bad-source-text-type",
    "bad-document-id-type",
    "bad-text-sha256-type",
])
def test_source_response_consistency_rejects_missing_or_invalid_fields(monkeypatch, case):
    leaked = f"缺字段泄漏原文-{case}"
    reply = _reply(leaked)
    if case == "missing-document-id":
        reply.pop("document_id")
    elif case == "missing-version-id":
        reply.pop("version_id")
    elif case == "missing-unit-id":
        reply.pop("unit_id")
    elif case == "missing-source-text":
        reply.pop("source_text")
    elif case == "missing-text-sha256":
        reply.pop("text_sha256")
    elif case == "bad-source-text-type":
        reply["source_text"] = [leaked]
    elif case == "bad-document-id-type":
        reply["document_id"] = 123
    elif case == "bad-text-sha256-type":
        reply["text_sha256"] = 123
    app, fake = _open_with_outcomes(monkeypatch, [httpx.Response(200, json=reply)])

    _source_buttons(app)[0].click().run()
    assert not app.exception and not app.error
    assert _source_gets(fake) == [("GET", DOC_PATH_A)]
    rendered = _rendered_text(app)
    assert workbench_ui.SOURCE_RESPONSE_UNVERIFIED_MESSAGE in rendered
    assert leaked not in rendered
    for internal in (SOURCE_ID, VERSION_ID, UNIT_ID):
        assert internal not in rendered

    app.run()
    assert not app.exception and not app.error
    assert _source_gets(fake) == [("GET", DOC_PATH_A)]


def test_source_response_consistency_rejects_unencodable_body_without_retry(monkeypatch):
    leaked = "异常正文"
    reply = _reply(leaked)
    reply["source_text"] = f"{leaked}\ud800"
    payload = json.dumps(reply, ensure_ascii=True).encode("ascii")
    assert json.loads(payload)["source_text"] == f"{leaked}\ud800"
    outcome = httpx.Response(
        200, content=payload, headers={"content-type": "application/json"},
    )
    app, fake = _open_with_outcomes(monkeypatch, [outcome])

    _source_buttons(app)[0].click().run()
    assert not app.exception and not app.error
    assert _source_gets(fake) == [("GET", DOC_PATH_A)]
    rendered = _rendered_text(app)
    assert workbench_ui.SOURCE_RESPONSE_UNVERIFIED_MESSAGE in rendered
    assert leaked not in rendered
    assert "\ud800" not in rendered
    assert "UnicodeEncodeError" not in rendered
    assert "Traceback" not in rendered

    app.run()
    assert not app.exception and not app.error
    assert _source_gets(fake) == [("GET", DOC_PATH_A)]


def test_source_response_consistency_rejects_wrong_digest(monkeypatch):
    leaked = "摘要不符泄漏原文"
    reply = _reply(leaked)
    reply["text_sha256"] = "0" * 64
    app, fake = _open_with_outcomes(monkeypatch, [httpx.Response(200, json=reply)])

    _source_buttons(app)[0].click().run()
    assert not app.exception and not app.error
    assert _source_gets(fake) == [("GET", DOC_PATH_A)]
    rendered = _rendered_text(app)
    assert workbench_ui.SOURCE_RESPONSE_UNVERIFIED_MESSAGE in rendered
    assert leaked not in rendered
    assert reply["text_sha256"] not in rendered


def test_source_response_consistency_rejects_changed_body(monkeypatch):
    original = "原始合成制度正文"
    changed = "正文变动泄漏原文"
    reply = _reply(original)
    reply["source_text"] = changed
    app, fake = _open_with_outcomes(monkeypatch, [httpx.Response(200, json=reply)])

    _source_buttons(app)[0].click().run()
    assert not app.exception and not app.error
    assert _source_gets(fake) == [("GET", DOC_PATH_A)]
    rendered = _rendered_text(app)
    assert workbench_ui.SOURCE_RESPONSE_UNVERIFIED_MESSAGE in rendered
    assert changed not in rendered
    assert original not in rendered
    assert reply["text_sha256"] not in rendered


def test_source_response_consistency_duplicate_positions_do_not_leak_rejected_text(monkeypatch):
    rejected = "重复位置泄漏甲"
    accepted = "重复位置正常乙"
    bad_reply = _reply(rejected)
    bad_reply["text_sha256"] = sha256("其他正文".encode("utf-8")).hexdigest()
    app, fake = _open_with_outcomes(monkeypatch, [
        httpx.Response(200, json=bad_reply),
        httpx.Response(200, json=_reply(accepted)),
    ])

    _source_buttons(app)[0].click().run()
    assert not app.exception and not app.error
    assert _source_gets(fake) == [("GET", DOC_PATH_A)]
    rendered = _rendered_text(app)
    assert workbench_ui.SOURCE_RESPONSE_UNVERIFIED_MESSAGE in rendered
    assert rejected not in rendered
    assert accepted not in rendered

    _source_buttons(app)[1].click().run()
    assert not app.exception and not app.error
    assert _source_gets(fake) == [("GET", DOC_PATH_A), ("GET", DOC_PATH_A)]
    rendered = _rendered_text(app)
    assert accepted in rendered
    assert rejected not in rendered
    assert workbench_ui.SOURCE_RESPONSE_UNVERIFIED_MESSAGE not in rendered


def test_source_response_consistency_404_stays_local_and_not_refetched(monkeypatch):
    app, fake = _open_with_outcomes(monkeypatch, [httpx.Response(404, json={})])

    _source_buttons(app)[0].click().run()
    assert not app.exception and not app.error
    assert _source_gets(fake) == [("GET", DOC_PATH_A)]
    assert "原文读取失败，未取得原文内容。" in _rendered_text(app)

    app.run()
    assert not app.exception and not app.error
    assert _source_gets(fake) == [("GET", DOC_PATH_A)]
    assert "原文读取失败" not in _rendered_text(app)
