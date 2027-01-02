"""EA-110: explicit source reads stay bound to the clicked page and locator."""

from __future__ import annotations

import copy
from hashlib import sha256

import httpx

from enterprise_rag.apps.enterprise_agent import ui as workbench_ui
from test_workbench_evidence import (
    ANALYST_TOKEN,
    VIEWER_TOKEN,
    FakeWorkbenchAPI,
    _open_app,
    _rendered_text,
    _report as _base_report,
    _source_response,
)

THREAD_ID = "thread-src"
RUN_ID = "run-src"
SOURCE_ID = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
VERSION_ID = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
UNIT_ID = "cccccccc-cccc-4ccc-8ccc-cccccccccccc"
SOURCE_ID_B = "dddddddd-dddd-4ddd-8ddd-dddddddddddd"
VERSION_ID_B = "eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee"
UNIT_ID_B = "ffffffff-ffff-4fff-8fff-ffffffffffff"
DOC_PATH_A = f"/agent/sources/{SOURCE_ID}/{VERSION_ID}/{UNIT_ID}"
DOC_PATH_B = f"/agent/sources/{SOURCE_ID}/{VERSION_ID_B}/{UNIT_ID_B}"


def _identity(token: str = ANALYST_TOKEN) -> str:
    return sha256(token.encode()).hexdigest()


def _key_hash(scope: str, report_id: str) -> str:
    return sha256(f"{scope}|{report_id}".encode()).hexdigest()[:16]


def _document_evidence(
    *, source_id: str = SOURCE_ID, version_id: str = VERSION_ID,
    unit_id: str = UNIT_ID, evidence_id: str = "ev-doc",
    content_hash: str = "hash-a",
) -> dict:
    return {
        "source_type": "document",
        "evidence_id": evidence_id,
        "snapshot": "qh-2026-06-v1",
        "document": {
            "source_id": source_id,
            "content_hash": content_hash,
            "locator": {
                "version_id": version_id,
                "unit_id": unit_id,
                "start_line": 1,
                "end_line": 2,
                "heading_path": ["仓库制度"],
            },
        },
    }


def _report(document: dict | None = None, *, task_id: str = RUN_ID) -> dict:
    document = _document_evidence() if document is None else document
    return _base_report(
        task_id=task_id,
        sections=[
            {"title": "仓库制度原文", "text": "合成制度正文", "evidence_id": document["evidence_id"]},
        ],
        evidence=[document],
        audit=[{
            "call_id": "call-doc",
            "tool": "warehouse_policy",
            "status": "ok",
            "code": "ok",
            "elapsed_ms": 1.0,
            "attempt": 1,
            "evidence_id": document["evidence_id"],
        }],
    )


def _two_document_report(*, swap: bool = False) -> dict:
    doc_a = _document_evidence(
        source_id=SOURCE_ID, version_id=VERSION_ID,
        unit_id=UNIT_ID, evidence_id="ev-doc-a", content_hash="hash-a",
    )
    doc_b = _document_evidence(
        source_id=SOURCE_ID_B, version_id=VERSION_ID_B,
        unit_id=UNIT_ID_B, evidence_id="ev-doc-b", content_hash="hash-b",
    )
    sections = [
        {"title": "制度甲", "text": "制度甲正文", "evidence_id": "ev-doc-a"},
        {"title": "制度乙", "text": "制度乙正文", "evidence_id": "ev-doc-b"},
    ]
    if swap:
        sections = [sections[1], sections[0]]
    audit = [
        {
            "call_id": "call-a", "tool": "warehouse_policy", "status": "ok",
            "code": "ok", "elapsed_ms": 1.0, "attempt": 1, "evidence_id": "ev-doc-a",
        },
        {
            "call_id": "call-b", "tool": "warehouse_policy", "status": "ok",
            "code": "ok", "elapsed_ms": 1.0, "attempt": 1, "evidence_id": "ev-doc-b",
        },
    ]
    return _base_report(
        task_id=RUN_ID, sections=sections, evidence=[doc_a, doc_b], audit=audit,
    )


def _run(run_id: str, report: dict) -> dict:
    return {"run_id": run_id, "task": {"kind": "overview"}, "report": report}


def _open_threaded(monkeypatch, fake: FakeWorkbenchAPI):
    app = _open_app(monkeypatch, fake)
    app.text_input[0].input(ANALYST_TOKEN).run()
    assert not app.exception and not app.error
    return app


def _source_buttons(app) -> list:
    return [button for button in app.button if button.label == "读取完整原文单元"]


def _source_gets(fake: FakeWorkbenchAPI) -> list[tuple[str, str]]:
    return [
        entry for entry in fake.requests
        if entry[0] == "GET" and entry[1].startswith("/agent/sources/")
    ]


def _section_intent(
    report: dict, *, index: int = 0, item_index: int = 0,
    thread: str = THREAD_ID, run_id: str = RUN_ID, token: str = ANALYST_TOKEN,
) -> dict:
    scope = f"{thread}:{run_id}"
    key_hash = _key_hash(scope, run_id)
    key_prefix = f"{key_hash}-{index}"
    item = report["evidence"][item_index]
    document = item["document"]
    binding = workbench_ui._source_read_binding(
        key_prefix=key_prefix,
        key_hash=key_hash,
        scope=scope,
        report_id=run_id,
        identity=_identity(token),
        thread=thread,
        run_id=run_id,
        item=item,
        source_id=document["source_id"],
        version_id=document["locator"]["version_id"],
        unit_id=document["locator"]["unit_id"],
    )
    return {
        "key_hash": key_hash,
        "key_prefix": key_prefix,
        "binding": binding,
        "state_key": f"{workbench_ui.SOURCE_READ_PREFIX}{key_hash}",
    }


def _intent_payload(intent: dict) -> dict:
    return {key: intent[key] for key in ("key_hash", "key_prefix", "binding")}


def _pending_keys(app) -> list[str]:
    return [
        key for key in app.session_state
        if isinstance(key, str) and key.startswith(workbench_ui.SOURCE_READ_PREFIX)
    ]


def test_source_read_binding_covers_identity_session_run_position_and_locator():
    report = _report()
    item = report["evidence"][0]
    document = item["document"]
    base = {
        "key_prefix": "abc-0",
        "key_hash": "abc",
        "scope": f"{THREAD_ID}:{RUN_ID}",
        "report_id": RUN_ID,
        "identity": _identity(ANALYST_TOKEN),
        "thread": THREAD_ID,
        "run_id": RUN_ID,
        "item": item,
        "source_id": document["source_id"],
        "version_id": document["locator"]["version_id"],
        "unit_id": document["locator"]["unit_id"],
    }
    baseline = workbench_ui._source_read_binding(**base)
    mutations = [
        {"identity": _identity(VIEWER_TOKEN)},
        {"thread": "thread-other"},
        {"run_id": "run-other"},
        {"scope": f"{THREAD_ID}:run-other"},
        {"report_id": "run-other"},
        {"key_prefix": "abc-1"},
        {"source_id": SOURCE_ID_B},
        {"version_id": VERSION_ID_B},
        {"unit_id": UNIT_ID_B},
        {"item": _document_evidence(content_hash="hash-b")},
    ]
    for change in mutations:
        changed = dict(base)
        changed.update(change)
        assert workbench_ui._source_read_binding(**changed) != baseline


def test_source_read_intent_stores_only_fingerprints():
    report = _report()
    intent = _section_intent(report)
    payload = _intent_payload(intent)
    serialized = str(payload)
    for forbidden in (
        ANALYST_TOKEN, SOURCE_ID, VERSION_ID, UNIT_ID,
        "合成制度正文", "hash-a",
    ):
        assert forbidden not in serialized
    assert "binding" in payload and "key_prefix" in payload and "key_hash" in payload


def test_source_read_section_click_rejects_same_position_version_swap(monkeypatch):
    report = _report()
    fake = FakeWorkbenchAPI(
        threads_enabled=True,
        runs={THREAD_ID: [_run(RUN_ID, report)]},
        source_outcomes=[httpx.Response(200, json=_source_response(
            "新版原文", source_id=SOURCE_ID,
            version_id=VERSION_ID_B, unit_id=UNIT_ID_B,
        ))],
    )
    app = _open_threaded(monkeypatch, fake)
    assert _source_gets(fake) == []
    assert len(_source_buttons(app)) == 2

    swapped = _report(_document_evidence(
        version_id=VERSION_ID_B, unit_id=UNIT_ID_B, content_hash="hash-b",
    ))
    fake.runs[THREAD_ID][0]["report"] = swapped
    _source_buttons(app)[0].click().run()
    assert not app.exception and not app.error
    assert _source_gets(fake) == []
    rendered = _rendered_text(app)
    assert workbench_ui.SOURCE_READ_INVALIDATED_MESSAGE in rendered
    assert "新版原文" not in rendered
    assert "合成制度原文" not in rendered

    _source_buttons(app)[0].click().run()
    assert not app.exception and not app.error
    assert _source_gets(fake) == [("GET", DOC_PATH_B)]
    assert "新版原文" in _rendered_text(app)

    app.run()
    assert not app.exception and not app.error
    assert _source_gets(fake) == [("GET", DOC_PATH_B)]
    assert "新版原文" not in _rendered_text(app)


def test_source_read_call_click_rejects_same_position_version_swap(monkeypatch):
    report = _report()
    fake = FakeWorkbenchAPI(
        threads_enabled=True,
        runs={THREAD_ID: [_run(RUN_ID, report)]},
        source_outcomes=[httpx.Response(200, json=_source_response(
            "调用区新版原文", source_id=SOURCE_ID,
            version_id=VERSION_ID_B, unit_id=UNIT_ID_B,
        ))],
    )
    app = _open_threaded(monkeypatch, fake)
    assert len(_source_buttons(app)) == 2

    fake.runs[THREAD_ID][0]["report"] = _report(_document_evidence(
        version_id=VERSION_ID_B, unit_id=UNIT_ID_B, content_hash="hash-b",
    ))
    _source_buttons(app)[1].click().run()
    assert not app.exception and not app.error
    assert _source_gets(fake) == []
    assert workbench_ui.SOURCE_READ_INVALIDATED_MESSAGE in _rendered_text(app)

    _source_buttons(app)[1].click().run()
    assert not app.exception and not app.error
    assert _source_gets(fake) == [("GET", DOC_PATH_B)]
    assert "调用区新版原文" in _rendered_text(app)


def test_source_read_duplicate_display_positions_are_isolated(monkeypatch):
    report = _report()
    fake = FakeWorkbenchAPI(
        threads_enabled=True,
        runs={THREAD_ID: [_run(RUN_ID, report)]},
        source_outcomes=[
            httpx.Response(200, json=_source_response(
                "章节原文", source_id=SOURCE_ID,
                version_id=VERSION_ID, unit_id=UNIT_ID,
            )),
            httpx.Response(200, json=_source_response(
                "调用原文", source_id=SOURCE_ID,
                version_id=VERSION_ID, unit_id=UNIT_ID,
            )),
            httpx.Response(200, json=_source_response(
                "章节再次原文", source_id=SOURCE_ID,
                version_id=VERSION_ID, unit_id=UNIT_ID,
            )),
        ],
    )
    app = _open_threaded(monkeypatch, fake)
    assert _source_gets(fake) == []

    _source_buttons(app)[0].click().run()
    assert not app.exception and not app.error
    assert _source_gets(fake) == [("GET", DOC_PATH_A)]
    rendered = _rendered_text(app)
    assert "章节原文" in rendered
    assert "调用原文" not in rendered

    _source_buttons(app)[1].click().run()
    assert not app.exception and not app.error
    assert _source_gets(fake) == [("GET", DOC_PATH_A), ("GET", DOC_PATH_A)]
    rendered = _rendered_text(app)
    assert "调用原文" in rendered
    assert "章节原文" not in rendered

    _source_buttons(app)[0].click().run()
    assert not app.exception and not app.error
    assert len(_source_gets(fake)) == 3
    assert "章节再次原文" in _rendered_text(app)

    app.run()
    assert not app.exception and not app.error
    assert len(_source_gets(fake)) == 3
    assert "章节再次原文" not in _rendered_text(app)


def test_source_read_duplicate_evidence_items_read_independently(monkeypatch):
    doc_a = _document_evidence(
        version_id=VERSION_ID, unit_id=UNIT_ID,
        evidence_id="ev-dup", content_hash="hash-a",
    )
    doc_b = _document_evidence(
        version_id=VERSION_ID_B, unit_id=UNIT_ID_B,
        evidence_id="ev-dup", content_hash="hash-b",
    )
    report = _base_report(
        task_id=RUN_ID,
        sections=[{"title": "制度章节", "text": "制度正文", "evidence_id": "ev-dup"}],
        evidence=[doc_a, doc_b],
        audit=[{
            "call_id": "call-dup", "tool": "warehouse_policy", "status": "ok",
            "code": "ok", "elapsed_ms": 1.0, "attempt": 1, "evidence_id": "ev-dup",
        }],
    )
    fake = FakeWorkbenchAPI(
        threads_enabled=True,
        runs={THREAD_ID: [_run(RUN_ID, report)]},
        source_outcomes=[
            httpx.Response(200, json=_source_response(
                "重复项甲原文", source_id=SOURCE_ID,
                version_id=VERSION_ID, unit_id=UNIT_ID,
            )),
            httpx.Response(200, json=_source_response(
                "重复项乙原文", source_id=SOURCE_ID,
                version_id=VERSION_ID_B, unit_id=UNIT_ID_B,
            )),
        ],
    )
    app = _open_threaded(monkeypatch, fake)
    buttons = _source_buttons(app)
    assert len(buttons) == 2

    buttons[0].click().run()
    assert not app.exception and not app.error
    assert _source_gets(fake) == [("GET", DOC_PATH_A)]
    assert "重复项甲原文" in _rendered_text(app)

    buttons = _source_buttons(app)
    buttons[1].click().run()
    assert not app.exception and not app.error
    assert _source_gets(fake) == [("GET", DOC_PATH_A), ("GET", DOC_PATH_B)]
    rendered = _rendered_text(app)
    assert "重复项乙原文" in rendered
    assert "重复项甲原文" not in rendered


def test_source_read_intent_invalidated_when_sections_reorder(monkeypatch):
    report = _two_document_report()
    fake = FakeWorkbenchAPI(
        threads_enabled=True, runs={THREAD_ID: [_run(RUN_ID, report)]},
    )
    app = _open_threaded(monkeypatch, fake)
    intent = _section_intent(report, index=0, item_index=0)
    fake.runs[THREAD_ID][0]["report"] = _two_document_report(swap=True)
    app.session_state[intent["state_key"]] = _intent_payload(intent)
    app.run()

    assert not app.exception and not app.error
    assert _source_gets(fake) == []
    assert workbench_ui.SOURCE_READ_INVALIDATED_MESSAGE in _rendered_text(app)
    assert _pending_keys(app) == []

    _source_buttons(app)[0].click().run()
    assert not app.exception and not app.error
    assert _source_gets(fake) == [
        ("GET", f"/agent/sources/{SOURCE_ID_B}/{VERSION_ID_B}/{UNIT_ID_B}")
    ]


def test_source_read_intent_invalidated_when_position_removed(monkeypatch):
    report = _report()
    fake = FakeWorkbenchAPI(
        threads_enabled=True, runs={THREAD_ID: [_run(RUN_ID, report)]},
    )
    app = _open_threaded(monkeypatch, fake)
    intent = _section_intent(report)
    fake.runs[THREAD_ID][0]["report"] = _base_report(
        task_id=RUN_ID, sections=[], evidence=[], audit=[],
    )
    app.session_state[intent["state_key"]] = _intent_payload(intent)
    app.run()

    assert not app.exception and not app.error
    assert _source_gets(fake) == []
    assert workbench_ui.SOURCE_READ_INVALIDATED_MESSAGE in _rendered_text(app)
    assert _pending_keys(app) == []


def test_source_read_intent_dropped_when_run_evicted(monkeypatch):
    report = _report()
    fake = FakeWorkbenchAPI(
        threads_enabled=True, runs={THREAD_ID: [_run(RUN_ID, report)]},
    )
    app = _open_threaded(monkeypatch, fake)
    intent = _section_intent(report)
    fake.runs[THREAD_ID] = []
    app.session_state[intent["state_key"]] = _intent_payload(intent)
    app.run()

    assert not app.exception and not app.error
    assert _source_gets(fake) == []
    assert _pending_keys(app) == []


def test_source_read_intent_invalidated_when_locator_becomes_incomplete(monkeypatch):
    report = _report()
    fake = FakeWorkbenchAPI(
        threads_enabled=True,
        runs={THREAD_ID: [_run(RUN_ID, report)]},
        source_outcomes=[httpx.Response(200, json=_source_response(
            "恢复后原文", source_id=SOURCE_ID,
            version_id=VERSION_ID, unit_id=UNIT_ID,
        ))],
    )
    app = _open_threaded(monkeypatch, fake)
    intent = _section_intent(report)
    changed = copy.deepcopy(report)
    del changed["evidence"][0]["document"]["locator"]["unit_id"]
    fake.runs[THREAD_ID][0]["report"] = changed
    app.session_state[intent["state_key"]] = _intent_payload(intent)
    app.run()

    assert not app.exception and not app.error
    assert _source_gets(fake) == []
    rendered = _rendered_text(app)
    assert workbench_ui.SOURCE_READ_INVALIDATED_MESSAGE in rendered
    assert "原文定位信息不完整，无法读取完整单元。" in rendered
    assert _pending_keys(app) == []
    assert not _source_buttons(app)

    fake.runs[THREAD_ID][0]["report"] = report
    app.run()
    assert not app.exception and not app.error
    _source_buttons(app)[0].click().run()
    assert not app.exception and not app.error
    assert _source_gets(fake) == [("GET", DOC_PATH_A)]
    assert "恢复后原文" in _rendered_text(app)


def test_source_read_intent_rejects_identity_and_thread_switch(monkeypatch):
    report = _report()
    other_report = _report(task_id="run-other")
    fake = FakeWorkbenchAPI(
        threads_enabled=True,
        runs={
            THREAD_ID: [_run(RUN_ID, report)],
            "thread-other": [_run("run-other", other_report)],
        },
    )
    app = _open_threaded(monkeypatch, fake)
    intent = _section_intent(report)

    app.text_input[0].input(VIEWER_TOKEN).run()
    assert not app.exception and not app.error
    assert _source_gets(fake) == []
    app.session_state[intent["state_key"]] = _intent_payload(intent)
    app.run()
    assert not app.exception and not app.error
    assert _source_gets(fake) == []
    assert workbench_ui.SOURCE_READ_INVALIDATED_MESSAGE in _rendered_text(app)
    assert _pending_keys(app) == []

    app.text_input[0].input(ANALYST_TOKEN).run()
    assert not app.exception and not app.error
    old_intent = _section_intent(report)
    next(box for box in app.selectbox if box.label == "当前会话").select("thread-other").run()
    assert not app.exception and not app.error
    assert _source_gets(fake) == []
    app.session_state[old_intent["state_key"]] = _intent_payload(old_intent)
    app.run()
    assert not app.exception and not app.error
    assert _source_gets(fake) == []
    assert workbench_ui.SOURCE_READ_INVALIDATED_MESSAGE in _rendered_text(app)
    assert _pending_keys(app) == []


def test_source_read_403_stays_local_and_not_refetched(monkeypatch):
    report = _report()
    fake = FakeWorkbenchAPI(
        threads_enabled=True,
        runs={THREAD_ID: [_run(RUN_ID, report)]},
        source_outcomes=[httpx.Response(403, json={})],
    )
    app = _open_threaded(monkeypatch, fake)
    _source_buttons(app)[0].click().run()
    assert not app.exception and not app.error
    assert _source_gets(fake) == [("GET", DOC_PATH_A)]
    assert "原文读取失败：当前角色无权读取该原文。" in _rendered_text(app)

    app.run()
    assert not app.exception and not app.error
    assert _source_gets(fake) == [("GET", DOC_PATH_A)]
    assert "原文读取失败" not in _rendered_text(app)
