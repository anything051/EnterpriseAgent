"""EA-109: evidence navigation uses one-shot callback intents without extra reruns."""

from __future__ import annotations

import copy
from hashlib import sha256

import pytest

from enterprise_rag.apps.enterprise_agent import ui as workbench_ui
from test_workbench_api import _click
from test_workbench_scenarios import _select_index
from test_workbench_trace import (
    ANALYST_TOKEN,
    VIEWER_TOKEN,
    FakeWorkbenchAPI,
    _open_app,
    _rendered_text,
    _report,
)

THREAD_ID = "thread-demo"
RUN_ID = "run-b200"
SHARED_EVIDENCE_ID = "ev-stock-shared"
SNAPSHOT = "qh-2026-06-v1"


def _identity(token: str = ANALYST_TOKEN) -> str:
    return sha256(token.encode()).hexdigest()


def _key_hash(scope: str, report_id: str) -> str:
    return sha256(f"{scope}|{report_id}".encode()).hexdigest()[:16]


def _report_for(
    task_id: str,
    *,
    evidence_id: str = SHARED_EVIDENCE_ID,
    stock_text: str = "B200 在库 7 件",
    on_hand: int = 7,
    endpoint: str = "/inventory/B200",
    audit_order: tuple[int, ...] = (0, 1, 2),
    section_order: tuple[int, ...] = (0, 1, 2),
) -> dict:
    audit = [
        {
            "call_id": "call-sales",
            "tool": "sales_summary",
            "status": "ok",
            "code": "ok",
            "elapsed_ms": 10.0,
            "attempt": 1,
            "evidence_id": "ev-sales",
        },
        {
            "call_id": "call-stock",
            "tool": "inventory_status",
            "status": "ok",
            "code": "ok",
            "elapsed_ms": 12.0,
            "attempt": 1,
            "evidence_id": evidence_id,
        },
        {
            "call_id": "call-policy",
            "tool": "warehouse_policy",
            "status": "ok",
            "code": "ok",
            "elapsed_ms": 8.0,
            "attempt": 1,
            "evidence_id": "ev-policy",
        },
    ]
    evidence = [
        {
            "source_type": "sql",
            "evidence_id": "ev-sales",
            "snapshot": SNAPSHOT,
            "query_id": "daily_sales_v1",
            "parameters": {"day": "2026-06-02", "region": "华南"},
            "data": {"order_count": 1, "units": 6, "revenue_cents": 48000},
        },
        {
            "source_type": "api",
            "evidence_id": evidence_id,
            "snapshot": SNAPSHOT,
            "endpoint": endpoint,
            "data": {
                "sku": "B200",
                "snapshot": SNAPSHOT,
                "on_hand": on_hand,
                "reserved": 2,
                "safety_stock": 8,
            },
        },
        {
            "source_type": "document",
            "evidence_id": "ev-policy",
            "snapshot": SNAPSHOT,
            "document": {
                "source_id": "doc-policy",
                "locator": {
                    "start_line": 1,
                    "end_line": 2,
                    "version_id": "doc-version-demo",
                    "unit_id": "unit-demo",
                },
            },
        },
    ]
    sections = [
        {"title": "销售汇总", "text": "销售正文", "evidence_id": "ev-sales"},
        {"title": "库存快照", "text": stock_text, "evidence_id": evidence_id},
        {"title": "仓库制度", "text": "制度正文", "evidence_id": "ev-policy"},
    ]
    return _report(
        task_id=task_id,
        audit=[audit[index] for index in audit_order],
        evidence=evidence,
        sections=[sections[index] for index in section_order],
    )


def _run(run_id: str, report: dict) -> dict:
    return {"run_id": run_id, "task": {"kind": "overview"}, "report": report}


def _open(monkeypatch, runs: list[dict], *, token: str = ANALYST_TOKEN):
    fake = FakeWorkbenchAPI(
        threads_enabled=True,
        runs={THREAD_ID: runs},
    )
    app = _open_app(monkeypatch, fake)
    app.text_input[0].input(token).run()
    assert not app.exception and not app.error
    return app, fake


def _intent_for(
    report: dict,
    direction: str,
    *,
    scope: str = f"{THREAD_ID}:{RUN_ID}",
    report_id: str = RUN_ID,
    identity: str | None = None,
    thread: str | None = THREAD_ID,
    run_id: str | None = RUN_ID,
) -> dict:
    audit = report["audit"]
    evidence = report["evidence"]
    sections = report["sections"]
    links = workbench_ui.evidence_links(audit, evidence, sections)
    key_hash = _key_hash(scope, report_id)
    common = {
        "scope": scope,
        "report_id": report_id,
        "identity": identity if identity is not None else _identity(),
        "thread": thread,
        "run_id": run_id,
        "audit": audit,
        "evidence": evidence,
        "sections": sections,
    }
    if direction == "to_call":
        intent = workbench_ui._evidence_navigation_intent(
            "to_call", key_hash, links["sections"][1],
            section_index=1, **common,
        )
    else:
        intent = workbench_ui._evidence_navigation_intent(
            "to_section", key_hash, links["calls"][1],
            call_index=1, **common,
        )
    assert intent is not None
    return intent


def _window(requests: list[tuple[str, str]], before: int) -> list[tuple[str, str]]:
    return requests[before:]


def _expected_window() -> list[tuple[str, str]]:
    return [
        ("GET", "/agent/session"),
        ("GET", "/agent/threads"),
        ("GET", f"/agent/threads/{THREAD_ID}/runs"),
    ]


def _nav_keys(app) -> list[str]:
    return [
        key for key in app.session_state
        if isinstance(key, str) and key.startswith(workbench_ui.EVIDENCE_NAV_PREFIX)
    ]


def _focus_keys(app) -> list[str]:
    return [
        key for key in app.session_state
        if isinstance(key, str) and key.startswith("section-focus-")
    ]


def test_evidence_navigation_buttons_issue_one_read_window(monkeypatch):
    report = _report_for(RUN_ID)
    app, fake = _open(monkeypatch, [_run(RUN_ID, report)])
    key_hash = _key_hash(f"{THREAD_ID}:{RUN_ID}", RUN_ID)

    before = len(fake.requests)
    _click(app, "定位对应调用", index=1)
    assert not app.exception and not app.error
    assert _window(fake.requests, before) == _expected_window()
    assert app.session_state.get(f"trace-call-{key_hash}") == 1
    assert not _focus_keys(app)
    assert not _nav_keys(app)

    before = len(fake.requests)
    _click(app, "定位对应章节")
    assert not app.exception and not app.error
    assert _window(fake.requests, before) == _expected_window()
    assert app.session_state.get(f"trace-call-{key_hash}") == 1
    assert app.session_state.get(f"section-focus-{key_hash}") == 1
    assert not _nav_keys(app)
    assert "▶ 当前定位章节" in _rendered_text(app)

    next(box for box in app.selectbox if box.label == "查看单次调用依据").select_index(0).run()
    assert not app.exception and not app.error
    assert app.session_state.get(f"trace-call-{key_hash}") == 0
    assert not _focus_keys(app)
    assert not _nav_keys(app)


def test_evidence_navigation_intent_does_not_store_report_credentials_or_question():
    report = _report_for(RUN_ID)
    question = "合成问题不得写入定位意图"
    report["question"] = question
    for direction in ("to_call", "to_section"):
        intent = _intent_for(report, direction)
        serialized = str(intent)
        for forbidden in (
            ANALYST_TOKEN, question, "B200 在库 7 件", "销售正文", "制度正文",
            "on_hand", "safety_stock",
        ):
            assert forbidden not in serialized
        assert "report" not in intent and "question" not in intent and "token" not in intent


def _reorder_sections(report: dict) -> dict:
    changed = copy.deepcopy(report)
    changed["sections"] = [
        changed["sections"][0], changed["sections"][2], changed["sections"][1],
    ]
    return changed


def _reorder_calls(report: dict) -> dict:
    changed = copy.deepcopy(report)
    changed["audit"] = [
        changed["audit"][0], changed["audit"][2], changed["audit"][1],
    ]
    return changed


def _missing_target(report: dict) -> dict:
    changed = copy.deepcopy(report)
    changed["sections"] = [
        section for section in changed["sections"]
        if section.get("evidence_id") != SHARED_EVIDENCE_ID
    ]
    return changed


def _same_id_swapped_evidence(report: dict) -> dict:
    changed = copy.deepcopy(report)
    for item in changed["evidence"]:
        if item.get("evidence_id") == SHARED_EVIDENCE_ID:
            item["data"]["on_hand"] = 99
            item["endpoint"] = "/inventory/C300"
    return changed


def _ambiguous_evidence(report: dict) -> dict:
    changed = copy.deepcopy(report)
    duplicate = next(
        item for item in changed["evidence"]
        if item.get("evidence_id") == SHARED_EVIDENCE_ID
    )
    changed["evidence"].append(copy.deepcopy(duplicate))
    return changed


def _ambiguous_sections(report: dict) -> dict:
    changed = copy.deepcopy(report)
    duplicate = next(
        section for section in changed["sections"]
        if section.get("evidence_id") == SHARED_EVIDENCE_ID
    )
    changed["sections"].append(copy.deepcopy(duplicate))
    return changed


@pytest.mark.parametrize(
    "mutate",
    [
        _reorder_sections,
        _reorder_calls,
        _missing_target,
        _same_id_swapped_evidence,
        _ambiguous_evidence,
        _ambiguous_sections,
    ],
)
@pytest.mark.parametrize("direction", ["to_call", "to_section"])
def test_evidence_navigation_invalidates_when_report_version_changes(
    monkeypatch, mutate, direction,
):
    report = _report_for(RUN_ID)
    app, fake = _open(monkeypatch, [_run(RUN_ID, report)])
    key_hash = _key_hash(f"{THREAD_ID}:{RUN_ID}", RUN_ID)
    intent = _intent_for(report, direction)

    app.session_state[f"trace-call-{key_hash}"] = 0 if direction == "to_call" else 1
    app.session_state[f"section-focus-{key_hash}"] = 1
    app.session_state[f"{workbench_ui.EVIDENCE_NAV_PREFIX}{key_hash}"] = intent
    fake.runs[THREAD_ID][0]["report"] = mutate(report)
    app.run()
    assert not app.exception and not app.error
    assert not _nav_keys(app)
    assert not _focus_keys(app)
    assert app.session_state.get(f"trace-call-{key_hash}") == (
        0 if direction == "to_call" else 1
    )


def test_evidence_navigation_same_local_id_across_reports_is_not_reused(monkeypatch):
    run_a = _report_for(
        "run-a", evidence_id=SHARED_EVIDENCE_ID, stock_text="B200 在库 7 件",
        on_hand=7, endpoint="/inventory/B200",
    )
    run_b = _report_for(
        "run-b", evidence_id=SHARED_EVIDENCE_ID, stock_text="C300 在库 11 件",
        on_hand=11, endpoint="/inventory/C300", audit_order=(0, 2, 1),
    )
    app, fake = _open(monkeypatch, [_run("run-a", run_a), _run("run-b", run_b)])
    key_hash_a = _key_hash(f"{THREAD_ID}:run-a", "run-a")
    key_hash_b = _key_hash(f"{THREAD_ID}:run-b", "run-b")
    assert key_hash_a != key_hash_b

    intent_a = _intent_for(
        run_a, "to_call", scope=f"{THREAD_ID}:run-a", report_id="run-a", run_id="run-a",
    )
    _select_index(app, "会话记录", 1)
    assert not app.exception and not app.error
    assert app.session_state.get(f"trace-call-{key_hash_b}") == 0

    app.session_state[f"trace-call-{key_hash_b}"] = 0
    app.session_state[f"{workbench_ui.EVIDENCE_NAV_PREFIX}{key_hash_a}"] = intent_a
    app.run()
    assert not app.exception and not app.error
    assert not _nav_keys(app)
    assert app.session_state.get(f"trace-call-{key_hash_b}") == 0
    assert not _focus_keys(app)
    assert "C300 在库 11 件" in _rendered_text(app)

    before = len(fake.requests)
    _click(app, "定位对应调用", index=1)
    assert not app.exception and not app.error
    assert _window(fake.requests, before) == _expected_window()
    assert app.session_state.get(f"trace-call-{key_hash_b}") == 2
    assert f"trace-call-{key_hash_a}" not in app.session_state
    assert not _nav_keys(app)


def test_evidence_navigation_intent_discarded_when_identity_or_thread_switches(monkeypatch):
    report_a = _report_for("run-a")
    report_b = _report_for(
        "run-b", stock_text="C300 在库 11 件", on_hand=11, endpoint="/inventory/C300",
    )
    fake = FakeWorkbenchAPI(
        threads_enabled=True,
        runs={
            THREAD_ID: [_run("run-a", report_a)],
            "thread-other": [_run("run-b", report_b)],
        },
    )
    app = _open_app(monkeypatch, fake)
    app.text_input[0].input(ANALYST_TOKEN).run()
    assert not app.exception and not app.error
    key_hash_a = _key_hash(f"{THREAD_ID}:run-a", "run-a")
    intent_a = _intent_for(
        report_a, "to_call", scope=f"{THREAD_ID}:run-a", report_id="run-a", run_id="run-a",
    )
    app.session_state[f"trace-call-{key_hash_a}"] = 0
    app.session_state[f"section-focus-{key_hash_a}"] = 1
    app.session_state[f"{workbench_ui.EVIDENCE_NAV_PREFIX}{key_hash_a}"] = intent_a

    app.text_input[0].input(VIEWER_TOKEN).run()
    assert not app.exception and not app.error
    assert not _nav_keys(app)
    assert not _focus_keys(app)
    assert app.session_state.get(f"trace-call-{key_hash_a}") in (None, 0)

    app.text_input[0].input(ANALYST_TOKEN).run()
    assert not app.exception and not app.error
    next(box for box in app.selectbox if box.label == "当前会话").select("thread-other").run()
    assert not app.exception and not app.error
    key_hash_b = _key_hash("thread-other:run-b", "run-b")
    assert app.session_state.get(f"trace-call-{key_hash_b}") == 0
    assert not _focus_keys(app)

    intent_b = _intent_for(
        report_a, "to_call", scope=f"{THREAD_ID}:run-a", report_id="run-a", run_id="run-a",
    )
    app.session_state[f"{workbench_ui.EVIDENCE_NAV_PREFIX}{key_hash_a}"] = intent_b
    app.run()
    assert not app.exception and not app.error
    assert not _nav_keys(app)
    assert app.session_state.get(f"trace-call-{key_hash_b}") == 0
    assert not _focus_keys(app)
