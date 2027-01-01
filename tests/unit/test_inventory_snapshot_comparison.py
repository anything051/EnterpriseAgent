"""EA-101: read-only cross-SKU comparison of fixed inventory snapshots."""

from __future__ import annotations

import copy
import json

from fastapi.testclient import TestClient
import httpx
import pytest

from enterprise_rag.apps.enterprise_agent import ui as workbench_ui
from enterprise_rag.apps.enterprise_agent.contracts import SNAPSHOT

from test_comparison_rehearsal import (
    ComparisonHarness,
    _select_record,
    _submit,
)
from test_same_scope_history import (
    _completed_overview_report,
    _inventory_evidence,
    _ok_step,
    _sales_evidence,
    _window_after,
)
from test_workbench_api import (
    ANALYST_TOKEN as API_ANALYST_TOKEN,
    _FakeRedisFactory,
    _all_text,
    _auth,
    _click,
    _select,
)
from test_workbench_memory import (
    ANALYST_TOKEN as MEMORY_ANALYST_TOKEN,
    VIEWER_TOKEN as MEMORY_VIEWER_TOKEN,
    FakeWorkbenchAPI,
    _enter_token,
    _open_app,
    _report,
)

CURRENT_STARTED = "2026-06-02T01:00:00+00:00"
LATER_STARTED = "2026-06-02T02:00:00+00:00"
DIFFERENCE_KEY = "差额（可用量−安全库存）"
SNAPSHOT_NAME = "qh-2026-06-v1"
SOUTH_SALES = {"order_count": 1, "units": 6, "revenue_cents": 48000}
INVENTORY_DATA = {
    "A100": {
        "sku": "A100", "snapshot": SNAPSHOT_NAME,
        "on_hand": 18, "reserved": 5, "safety_stock": 10,
    },
    "B200": {
        "sku": "B200", "snapshot": SNAPSHOT_NAME,
        "on_hand": 7, "reserved": 2, "safety_stock": 8,
    },
    "C300": {
        "sku": "C300", "snapshot": SNAPSHOT_NAME,
        "on_hand": 11, "reserved": 1, "safety_stock": 9,
    },
}
assert SNAPSHOT == SNAPSHOT_NAME


def _inventory_for(sku: str, **overrides) -> dict:
    data = dict(INVENTORY_DATA[sku])
    data.update(overrides)
    return _inventory_evidence(sku=sku, data=data)


def _overview_run(
    run_id: str, *, day: str = "2026-06-02", region: str = "华南",
    sku: str = "C300", started_at: str = LATER_STARTED,
    sales: dict | None = None, inventory: dict | None = None,
    report: dict | None = None, task: dict | None = None,
    question: str = "合成问题不得回显",
) -> dict:
    if report is None:
        report = _completed_overview_report(
            run_id, day=day, region=region, sku=sku,
            sales=sales if sales is not None else _sales_evidence(
                day=day, region=region, data=dict(SOUTH_SALES),
            ),
            inventory=inventory if inventory is not None else _inventory_for(sku),
        )
    return {
        "run_id": run_id,
        "started_at": started_at,
        "task": task if task is not None else {
            "kind": "overview", "question": question,
            "day": day, "region": region, "sku": sku,
        },
        "report": report,
    }


def _expected_row(
    sku: str, available: int, safety: int, difference: str,
    relation: str, positions,
) -> dict:
    return {
        "商品": sku,
        "可用量": available,
        "安全库存": safety,
        DIFFERENCE_KEY: difference,
        "阈值关系": relation,
        "来源序号": "第 " + "、".join(str(position) for position in positions) + " 条",
    }


def _table_rows(app) -> list[dict]:
    rows: list[dict] = []
    for element in app.table:
        value = element.value
        if hasattr(value, "to_dict"):
            raw_rows = value.to_dict("records")
        elif isinstance(value, list):
            raw_rows = [row for row in value if isinstance(row, dict)]
        elif isinstance(value, dict):
            raw_rows = [value]
        else:
            raw_rows = []
        for row in raw_rows:
            rows.append({
                key: (value.item() if hasattr(value, "item") else value)
                for key, value in row.items()
            })
    return rows


def _comparison_text(app) -> str:
    chunks = []
    for caption in app.caption:
        text = str(caption.value)
        if ("对照口径" in text or "固定快照" in text or "来源序号" in text
                or "不推断趋势" in text):
            chunks.append(text)
    for warning in app.warning:
        text = str(warning.value)
        if workbench_ui.INVENTORY_COMPARISON_TITLE in text:
            chunks.append(text)
    chunks.extend(json.dumps(row, ensure_ascii=False) for row in _table_rows(app))
    return "\n".join(chunks)


def _open_fake_app(monkeypatch, *, token: str, runs: dict):
    fake = FakeWorkbenchAPI(threads_enabled=True, runs=runs)
    app = _open_app(monkeypatch, fake)
    _enter_token(app, token)
    assert not app.exception and not app.error
    return app, fake


def test_seed_june_second_south_two_overviews_compare_b200_and_c300():
    runs = [
        _overview_run("run-b200", sku="B200", started_at=CURRENT_STARTED),
        _overview_run("run-c300", sku="C300", started_at=LATER_STARTED),
    ]
    for current in ("run-b200", "run-c300"):
        summary = workbench_ui._inventory_comparison(runs, current_run_id=current)
        assert summary["status"] == "ready"
        assert summary["day"] == "2026-06-02"
        assert summary["region"] == "华南"
        assert summary["snapshot"] == SNAPSHOT_NAME
        assert summary["order_count"] == 1
        assert summary["units"] == 6
        assert summary["revenue_cents"] == 48000
        assert summary["rows"] == [
            _expected_row("B200", 5, 8, "-3", "低于安全库存", [1]),
            _expected_row("C300", 10, 9, "+1", "高于安全库存", [2]),
        ]


def test_comparison_merges_duplicate_same_values_and_lists_positions():
    runs = [
        _overview_run("run-c300-a", sku="C300"),
        _overview_run("run-b200-a", sku="B200"),
        _overview_run("run-b200-b", sku="B200"),
        _overview_run("run-c300-b", sku="C300"),
    ]
    summary = workbench_ui._inventory_comparison(runs, current_run_id="run-b200-a")
    assert summary["status"] == "ready"
    assert summary["rows"] == [
        _expected_row("B200", 5, 8, "-3", "低于安全库存", [2, 3]),
        _expected_row("C300", 10, 9, "+1", "高于安全库存", [1, 4]),
    ]


def test_comparison_blocks_on_same_scope_sales_conflict():
    conflicting_sales = {"order_count": 1, "units": 3, "revenue_cents": 30000}
    runs = [
        _overview_run("run-b200", sku="B200"),
        _overview_run(
            "run-c300", sku="C300",
            sales=_sales_evidence(day="2026-06-02", region="华南", data=conflicting_sales),
        ),
    ]
    summary = workbench_ui._inventory_comparison(runs, current_run_id="run-c300")
    assert summary["status"] == "conflict"
    assert "销售汇总" in summary["reason"]
    assert "rows" not in summary


def test_comparison_blocks_on_same_sku_inventory_field_conflict():
    runs = [
        _overview_run("run-b200-a", sku="B200"),
        _overview_run(
            "run-b200-b", sku="B200",
            inventory=_inventory_for("B200", on_hand=9, reserved=2),
        ),
        _overview_run("run-c300", sku="C300"),
    ]
    summary = workbench_ui._inventory_comparison(runs, current_run_id="run-c300")
    assert summary["status"] == "conflict"
    assert "库存字段" in summary["reason"]
    assert "rows" not in summary


def test_comparison_includes_same_scope_a100_and_excludes_invalid_runs():
    runs = [
        _overview_run("run-current", sku="C300"),
        _overview_run("run-b200", sku="B200"),
        _overview_run("run-cross-day", sku="B200", day="2026-06-01"),
        _overview_run("run-cross-region", sku="B200", region="华东"),
        _overview_run("run-cross-sku", sku="A100"),
    ]
    partial = _completed_overview_report("run-partial", sku="B200")
    partial["status"] = "partial"
    partial["missing_tools"] = ["inventory_status"]
    runs.append(_overview_run("run-partial", sku="B200", report=partial))
    mismatched_report = _completed_overview_report("other-run", sku="B200")
    runs.append(_overview_run("run-mismatch", sku="B200", report=mismatched_report))
    bad_digest = _completed_overview_report("run-bad-digest", sku="B200")
    bad_digest["evidence"][0]["content_hash"] = "0" * 64
    runs.append(_overview_run("run-bad-digest", sku="B200", report=bad_digest))
    sku_mismatch_report = _completed_overview_report(
        "run-sku-mismatch", sku="A100",
    )
    runs.append(_overview_run(
        "run-sku-mismatch", sku="B200", report=sku_mismatch_report,
    ))
    summary = workbench_ui._inventory_comparison(runs, current_run_id="run-current")
    assert summary["status"] == "ready"
    assert summary["rows"] == [
        _expected_row("A100", 13, 10, "+3", "高于安全库存", [5]),
        _expected_row("B200", 5, 8, "-3", "低于安全库存", [2]),
        _expected_row("C300", 10, 9, "+1", "高于安全库存", [1]),
    ]


def test_comparison_requires_current_eligible_two_skus_and_verifiable_window():
    only_c300 = [_overview_run("run-c300", sku="C300")]
    assert workbench_ui._inventory_comparison(
        only_c300, current_run_id="run-c300",
    )["status"] == "insufficient"

    partial = _completed_overview_report("run-partial", sku="C300")
    partial["status"] = "partial"
    partial["missing_tools"] = ["inventory_status"]
    runs = [
        _overview_run("run-current", sku="C300", report=partial),
        _overview_run("run-b200", sku="B200"),
    ]
    assert workbench_ui._inventory_comparison(
        runs, current_run_id="run-current",
    )["status"] == "unavailable"

    duplicated = [
        _overview_run("run-c300", sku="C300"),
        _overview_run("run-b200", sku="B200"),
        _overview_run("run-c300", sku="C300"),
    ]
    assert workbench_ui._inventory_comparison(
        duplicated, current_run_id="run-c300",
    )["status"] == "unavailable"

    malformed = [
        _overview_run("run-c300", sku="C300"),
        {"task": {}, "report": None},
    ]
    assert workbench_ui._inventory_comparison(
        malformed, current_run_id="run-c300",
    )["status"] == "unavailable"


def test_comparison_parses_each_same_scope_candidate_once(monkeypatch):
    calls = []
    original = workbench_ui.evidence_links

    def counting(*args, **kwargs):
        calls.append(1)
        return original(*args, **kwargs)

    monkeypatch.setattr(workbench_ui, "evidence_links", counting)
    bad_digest = _completed_overview_report("run-bad-digest", sku="A100")
    bad_digest["evidence"][1]["content_hash"] = "0" * 64
    partial = _completed_overview_report("run-partial", sku="B200")
    partial["status"] = "partial"
    partial["missing_tools"] = ["inventory_status"]
    runs = [
        _overview_run("run-current", sku="C300"),
        _overview_run("run-b200", sku="B200"),
        _overview_run("run-a100", sku="A100"),
        _overview_run("run-bad-digest", sku="A100", report=bad_digest),
        _overview_run("run-partial", sku="B200", report=partial),
        _overview_run("run-cross", sku="B200", region="华东"),
    ]
    summary = workbench_ui._inventory_comparison(runs, current_run_id="run-current")
    assert summary["status"] == "ready"
    assert len(calls) == 4


def test_apptest_table_positions_switching_window_eviction_and_read_only(monkeypatch):
    runs_a = [
        _overview_run("run-c300", sku="C300"),
        _overview_run("run-b200", sku="B200"),
    ]
    runs_b = [
        _overview_run("run-b200-b", sku="B200"),
        _overview_run("run-c300-b", sku="C300"),
    ]
    app, fake = _open_fake_app(
        monkeypatch, token=MEMORY_ANALYST_TOKEN,
        runs={"thread-a": runs_a, "thread-b": runs_b},
    )
    _select(app, "当前会话", "thread-a")
    _select(app, "会话记录", "run-c300")
    assert not app.exception and not app.error

    expected = [
        _expected_row("B200", 5, 8, "-3", "低于安全库存", [2]),
        _expected_row("C300", 10, 9, "+1", "高于安全库存", [1]),
    ]
    assert _table_rows(app) == expected
    assert workbench_ui.INVENTORY_COMPARISON_TITLE in [
        item.value for item in app.subheader
    ]
    text = _all_text(app)
    assert "销售汇总一致（1 笔订单、6 件、销售额 ¥480.00）" in text
    assert f"固定快照 {SNAPSHOT_NAME}" in text
    assert "不推断趋势、采购量或盘点差异" in text
    assert text.count("销售汇总一致") == 1
    assert "¥960.00" not in text and "12 件" not in text

    comparison_text = _comparison_text(app)
    for hidden in (
        "run-c300", "run-b200", "ev-sales", "ev-stock", "合成问题不得回显",
    ):
        assert hidden not in comparison_text

    snapshot = copy.deepcopy(fake.runs)
    before = len(fake.requests)
    _select_record(app, "run-b200")
    assert not app.exception and not app.error
    assert _table_rows(app) == expected
    _window_after(fake, before, "thread-a")
    assert fake.runs == snapshot

    before = len(fake.requests)
    _select_record(app, "run-c300")
    assert not app.exception and not app.error
    assert _table_rows(app) == expected
    _window_after(fake, before, "thread-a")

    reordered = [runs_a[1], runs_a[0]]
    fake.runs["thread-a"] = reordered
    before = len(fake.requests)
    app.run()
    assert not app.exception and not app.error
    assert _table_rows(app) == [
        _expected_row("B200", 5, 8, "-3", "低于安全库存", [1]),
        _expected_row("C300", 10, 9, "+1", "高于安全库存", [2]),
    ]
    _window_after(fake, before, "thread-a")

    before = len(fake.requests)
    _select(app, "当前会话", "thread-b")
    _select(app, "会话记录", "run-c300-b")
    assert not app.exception and not app.error
    assert _table_rows(app) == [
        _expected_row("B200", 5, 8, "-3", "低于安全库存", [1]),
        _expected_row("C300", 10, 9, "+1", "高于安全库存", [2]),
    ]
    assert all(method == "GET" for method, _ in fake.requests[before:])

    fake.runs["thread-b"] = [runs_b[0]]
    before = len(fake.requests)
    app.run()
    assert not app.exception and not app.error
    assert _table_rows(app) == []
    assert workbench_ui.INVENTORY_COMPARISON_TITLE not in [
        item.value for item in app.subheader
    ]
    _window_after(fake, before, "thread-b")
    assert all(method == "GET" for method, _ in fake.requests)


def test_apptest_duplicates_conflicts_exclusions_and_restricted_role(monkeypatch):
    duplicate_runs = [
        _overview_run("run-c300-a", sku="C300"),
        _overview_run("run-b200-a", sku="B200"),
        _overview_run("run-b200-b", sku="B200"),
        _overview_run("run-c300-b", sku="C300"),
    ]
    app, fake = _open_fake_app(
        monkeypatch, token=MEMORY_ANALYST_TOKEN,
        runs={"thread-a": duplicate_runs},
    )
    _select(app, "会话记录", "run-c300-a")
    assert not app.exception and not app.error
    assert _table_rows(app) == [
        _expected_row("B200", 5, 8, "-3", "低于安全库存", [2, 3]),
        _expected_row("C300", 10, 9, "+1", "高于安全库存", [1, 4]),
    ]
    assert all(method == "GET" for method, _ in fake.requests)

    conflicting_sales = {"order_count": 1, "units": 3, "revenue_cents": 30000}
    sales_conflict_runs = [
        _overview_run("run-c300", sku="C300"),
        _overview_run(
            "run-b200", sku="B200",
            sales=_sales_evidence(
                day="2026-06-02", region="华南", data=conflicting_sales,
            ),
        ),
    ]
    conflict_app, _ = _open_fake_app(
        monkeypatch, token=MEMORY_ANALYST_TOKEN,
        runs={"thread-a": sales_conflict_runs},
    )
    _select(conflict_app, "会话记录", "run-c300")
    assert not conflict_app.exception and not conflict_app.error
    assert _table_rows(conflict_app) == []
    conflict_text = _all_text(conflict_app)
    assert workbench_ui.INVENTORY_COMPARISON_CONFLICT_WARNING in conflict_text
    assert "需核对" in conflict_text and "不任取最新记录" in conflict_text
    assert workbench_ui.INVENTORY_COMPARISON_TITLE not in [
        item.value for item in conflict_app.subheader
    ]

    inventory_conflict_runs = [
        _overview_run("run-c300", sku="C300"),
        _overview_run("run-b200-a", sku="B200"),
        _overview_run(
            "run-b200-b", sku="B200",
            inventory=_inventory_for("B200", on_hand=9, reserved=2),
        ),
    ]
    inventory_app, _ = _open_fake_app(
        monkeypatch, token=MEMORY_ANALYST_TOKEN,
        runs={"thread-a": inventory_conflict_runs},
    )
    _select(inventory_app, "会话记录", "run-c300")
    assert not inventory_app.exception and not inventory_app.error
    assert _table_rows(inventory_app) == []
    assert workbench_ui.INVENTORY_COMPARISON_CONFLICT_WARNING in _all_text(inventory_app)

    bad_digest = _completed_overview_report("run-bad-digest", sku="A100")
    bad_digest["evidence"][1]["content_hash"] = "0" * 64
    partial = _completed_overview_report("run-partial", sku="A100")
    partial["status"] = "partial"
    partial["missing_tools"] = ["inventory_status"]
    mismatched_report = _completed_overview_report("other-run", sku="A100")
    mixed_runs = [
        _overview_run("run-c300", sku="C300"),
        _overview_run("run-b200", sku="B200"),
        _overview_run("run-bad-digest", sku="A100", report=bad_digest),
        _overview_run("run-partial", sku="A100", report=partial),
        _overview_run("run-mismatch", sku="A100", report=mismatched_report),
        _overview_run("run-cross", sku="A100", day="2026-06-01"),
    ]
    mixed_app, mixed_fake = _open_fake_app(
        monkeypatch, token=MEMORY_ANALYST_TOKEN,
        runs={"thread-a": mixed_runs},
    )
    _select(mixed_app, "会话记录", "run-c300")
    assert not mixed_app.exception and not mixed_app.error
    assert _table_rows(mixed_app) == [
        _expected_row("B200", 5, 8, "-3", "低于安全库存", [2]),
        _expected_row("C300", 10, 9, "+1", "高于安全库存", [1]),
    ]
    assert all(method == "GET" for method, _ in mixed_fake.requests)

    viewer_app, _ = _open_fake_app(
        monkeypatch, token=MEMORY_VIEWER_TOKEN,
        runs={"thread-a": duplicate_runs},
    )
    _select(viewer_app, "会话记录", "run-c300-a")
    assert not viewer_app.exception and not viewer_app.error
    assert _table_rows(viewer_app) == []
    assert workbench_ui.INVENTORY_COMPARISON_TITLE not in [
        item.value for item in viewer_app.subheader
    ]
    assert workbench_ui.INVENTORY_COMPARISON_TITLE not in _all_text(viewer_app)


@pytest.fixture
def comparison_harness(monkeypatch):
    pytest.importorskip("langgraph.graph")
    import enterprise_rag.api.main as main_module

    monkeypatch.setattr(main_module, "Redis", _FakeRedisFactory)
    harness = ComparisonHarness(monkeypatch)
    app = harness.build_app()
    with TestClient(app) as client:
        harness.client = client
        original = httpx.Client.request
        monkeypatch.setattr(httpx.Client, "request", harness.redirect(original))
        try:
            yield harness
        finally:
            harness.memory_store.close()


def test_apptest_same_thread_two_south_overviews_cross_sku_table(comparison_harness):
    from test_demo_rehearsal import _work_snapshot

    harness = comparison_harness
    app = harness.open_app()
    assert not app.exception and not app.error
    app.text_input[0].input(API_ANALYST_TOKEN).run()
    assert not app.exception and not app.error
    _click(app, "新建会话")
    assert not app.exception and not app.error
    thread_id = next(box for box in app.selectbox if box.label == "当前会话").value

    _submit(
        app, kind="overview", day="2026-06-02", region="华南",
        question="核对 2026-06-02 华南销售与 B200 库存，并引用盘点差异制度。",
        sku="B200",
    )
    assert not app.exception and not app.error
    b200_run = harness.requests("PUT")[0]["path"].split("/")[5]
    _submit(
        app, kind="overview", day="2026-06-02", region="华南",
        question="核对 2026-06-02 华南销售与 C300 库存，并引用盘点差异制度。",
        sku="C300",
    )
    assert not app.exception and not app.error
    c300_run = harness.requests("PUT")[1]["path"].split("/")[5]

    runs = harness.client.get(
        f"/agent/threads/{thread_id}/runs", headers=_auth(API_ANALYST_TOKEN),
    ).json()
    positions = {row["run_id"]: index + 1 for index, row in enumerate(runs)}
    expected = [
        _expected_row("B200", 5, 8, "-3", "低于安全库存", [positions[b200_run]]),
        _expected_row("C300", 10, 9, "+1", "高于安全库存", [positions[c300_run]]),
    ]
    assert _table_rows(app) == expected
    text = _all_text(app)
    assert "销售汇总一致（1 笔订单、6 件、销售额 ¥480.00）" in text
    assert "¥960.00" not in text and "12 件" not in text
    assert f"固定快照 {SNAPSHOT_NAME}" in text
    assert "不推断趋势、采购量或盘点差异" in text

    baseline = _work_snapshot(harness)
    _select_record(app, b200_run)
    assert not app.exception and not app.error
    assert _table_rows(app) == expected
    _select_record(app, c300_run)
    assert not app.exception and not app.error
    assert _table_rows(app) == expected
    assert _work_snapshot(harness) == baseline

    comparison_text = _comparison_text(app)
    for hidden in (b200_run, c300_run, API_ANALYST_TOKEN):
        assert hidden not in comparison_text


def _conflict_line(field: str, groups: str, sku: str | None = None) -> str:
    if sku is None:
        return workbench_ui.INVENTORY_CONFLICT_SALES_LINE_TEMPLATE.format(
            field=field, groups=groups,
        )
    return workbench_ui.INVENTORY_CONFLICT_SKU_LINE_TEMPLATE.format(
        sku=sku, field=field, groups=groups,
    )


def _conflict_trace_text(app) -> str:
    chunks = []
    for caption in app.caption:
        text = str(caption.value)
        if "冲突只读溯源" in text or "存在分歧" in text:
            chunks.append(text)
    for warning in app.warning:
        text = str(warning.value)
        if workbench_ui.INVENTORY_COMPARISON_TITLE in text:
            chunks.append(text)
    return "\n".join(chunks)


def test_conflict_trace_sales_only_groups_same_values_by_position():
    runs = [
        _overview_run("run-c300", sku="C300", sales=_sales_evidence(
            day="2026-06-02", region="华南",
            data={"order_count": 1, "units": 6, "revenue_cents": 48000},
        )),
        _overview_run("run-b200", sku="B200", sales=_sales_evidence(
            day="2026-06-02", region="华南",
            data={"order_count": 1, "units": 3, "revenue_cents": 30000},
        )),
        _overview_run("run-a100", sku="A100", sales=_sales_evidence(
            day="2026-06-02", region="华南",
            data={"order_count": 1, "units": 6, "revenue_cents": 48000},
        )),
    ]
    summary = workbench_ui._inventory_comparison(runs, current_run_id="run-c300")
    assert summary["status"] == "conflict"
    assert "rows" not in summary
    assert "销售汇总" in summary["reason"]
    assert "库存字段" not in summary["reason"]
    assert summary["inventory"] == []
    assert summary["sales"] == [
        {"field": "件数", "groups": [[1, 3], [2]]},
        {"field": "销售额", "groups": [[1, 3], [2]]},
    ]
    assert workbench_ui._inventory_conflict_lines(summary) == [
        _conflict_line("件数", "第 1、3 条；第 2 条"),
        _conflict_line("销售额", "第 1、3 条；第 2 条"),
    ]


def test_conflict_trace_inventory_only_compares_on_hand_and_reserved_not_available():
    runs = [
        _overview_run("run-c300", sku="C300"),
        _overview_run("run-b200-a", sku="B200"),
        _overview_run(
            "run-b200-b", sku="B200",
            inventory=_inventory_for("B200", on_hand=9, reserved=4),
        ),
    ]
    summary = workbench_ui._inventory_comparison(runs, current_run_id="run-c300")
    assert summary["status"] == "conflict"
    assert summary["sales"] == []
    assert summary["inventory"] == [{
        "sku": "B200",
        "fields": [
            {"field": "在库", "groups": [[2], [3]]},
            {"field": "预留", "groups": [[2], [3]]},
        ],
    }]
    assert workbench_ui._inventory_conflict_lines(summary) == [
        _conflict_line("在库", "第 2 条；第 3 条", sku="B200"),
        _conflict_line("预留", "第 2 条；第 3 条", sku="B200"),
    ]
    assert 9 - 4 == 7 - 2


def test_conflict_trace_collects_sales_and_inventory_conflicts_together():
    runs = [
        _overview_run("run-c300", sku="C300"),
        _overview_run("run-b200-a", sku="B200"),
        _overview_run(
            "run-b200-b", sku="B200",
            inventory=_inventory_for("B200", on_hand=9, reserved=2),
            sales=_sales_evidence(
                day="2026-06-02", region="华南",
                data={"order_count": 2, "units": 6, "revenue_cents": 48000},
            ),
        ),
    ]
    summary = workbench_ui._inventory_comparison(runs, current_run_id="run-c300")
    assert summary["status"] == "conflict"
    assert "销售汇总" in summary["reason"] and "库存字段" in summary["reason"]
    assert summary["sales"] == [{"field": "订单数", "groups": [[1, 2], [3]]}]
    assert summary["inventory"] == [{
        "sku": "B200",
        "fields": [{"field": "在库", "groups": [[2], [3]]}],
    }]


def test_conflict_trace_groups_duplicate_same_values_and_third_differing_value():
    runs = [
        _overview_run("run-c300", sku="C300"),
        _overview_run("run-b200-a", sku="B200"),
        _overview_run("run-b200-b", sku="B200"),
        _overview_run(
            "run-b200-c", sku="B200",
            inventory=_inventory_for("B200", on_hand=9, reserved=2),
        ),
    ]
    summary = workbench_ui._inventory_comparison(runs, current_run_id="run-c300")
    assert summary["inventory"] == [{
        "sku": "B200",
        "fields": [{"field": "在库", "groups": [[2, 3], [4]]}],
    }]
    assert workbench_ui._inventory_conflict_lines(summary) == [
        _conflict_line("在库", "第 2、3 条；第 4 条", sku="B200"),
    ]


def test_conflict_trace_excludes_cross_scope_bad_digest_and_unrelated_products():
    bad_digest = _completed_overview_report(
        "run-bad-digest", sku="B200",
        inventory=_inventory_for("B200", on_hand=99),
    )
    bad_digest["evidence"][1]["content_hash"] = "0" * 64
    runs = [
        _overview_run("run-c300", sku="C300"),
        _overview_run("run-b200-a", sku="B200"),
        _overview_run(
            "run-b200-b", sku="B200",
            inventory=_inventory_for("B200", on_hand=9, reserved=2),
        ),
        _overview_run("run-bad-digest", sku="B200", report=bad_digest),
        _overview_run(
            "run-cross-day", sku="B200", day="2026-06-01",
            inventory=_inventory_for("B200", on_hand=88, reserved=2),
        ),
        _overview_run(
            "run-cross-region", sku="B200", region="华东",
            inventory=_inventory_for("B200", on_hand=77, reserved=2),
        ),
        _overview_run(
            "run-unrelated", sku="D400",
            inventory=_inventory_evidence(
                sku="D400",
                data={
                    "sku": "D400", "snapshot": SNAPSHOT_NAME,
                    "on_hand": 66, "reserved": 1, "safety_stock": 5,
                },
            ),
        ),
    ]
    summary = workbench_ui._inventory_comparison(runs, current_run_id="run-c300")
    assert summary["status"] == "conflict"
    assert summary["sales"] == []
    assert summary["inventory"] == [{
        "sku": "B200",
        "fields": [{"field": "在库", "groups": [[2], [3]]}],
    }]


def test_conflict_trace_hidden_when_current_or_mapping_untrustworthy():
    partial = _completed_overview_report("run-current", sku="C300")
    partial["status"] = "partial"
    partial["missing_tools"] = ["inventory_status"]
    runs = [
        _overview_run("run-current", sku="C300", report=partial),
        _overview_run("run-b200", sku="B200"),
        _overview_run(
            "run-b200-b", sku="B200",
            inventory=_inventory_for("B200", on_hand=9, reserved=2),
        ),
    ]
    summary = workbench_ui._inventory_comparison(runs, current_run_id="run-current")
    assert summary["status"] == "unavailable"
    assert "sales" not in summary and "inventory" not in summary

    duplicated = [
        _overview_run("run-c300", sku="C300"),
        _overview_run("run-b200", sku="B200"),
        _overview_run(
            "run-b200-b", sku="B200",
            inventory=_inventory_for("B200", on_hand=9, reserved=2),
        ),
        _overview_run("run-b200", sku="B200"),
    ]
    summary = workbench_ui._inventory_comparison(duplicated, current_run_id="run-c300")
    assert summary["status"] == "unavailable"
    assert "sales" not in summary and "inventory" not in summary


def test_conflict_path_parses_each_same_scope_candidate_once(monkeypatch):
    calls = []
    original = workbench_ui.evidence_links

    def counting(*args, **kwargs):
        calls.append(1)
        return original(*args, **kwargs)

    monkeypatch.setattr(workbench_ui, "evidence_links", counting)
    bad_digest = _completed_overview_report("run-bad-digest", sku="A100")
    bad_digest["evidence"][1]["content_hash"] = "0" * 64
    partial = _completed_overview_report("run-partial", sku="B200")
    partial["status"] = "partial"
    partial["missing_tools"] = ["inventory_status"]
    runs = [
        _overview_run("run-current", sku="C300"),
        _overview_run("run-b200", sku="B200"),
        _overview_run(
            "run-b200-conflict", sku="B200",
            inventory=_inventory_for("B200", on_hand=9, reserved=2),
        ),
        _overview_run("run-a100", sku="A100"),
        _overview_run("run-bad-digest", sku="A100", report=bad_digest),
        _overview_run("run-partial", sku="B200", report=partial),
        _overview_run("run-cross", sku="B200", region="华东"),
    ]
    summary = workbench_ui._inventory_comparison(runs, current_run_id="run-current")
    assert summary["status"] == "conflict"
    assert len(calls) == 5


def test_apptest_conflict_trace_sales_only_and_inventory_only(monkeypatch):
    conflicting_sales = {"order_count": 1, "units": 3, "revenue_cents": 30000}
    sales_runs = [
        _overview_run("run-c300", sku="C300"),
        _overview_run(
            "run-b200", sku="B200",
            sales=_sales_evidence(
                day="2026-06-02", region="华南", data=conflicting_sales,
            ),
        ),
    ]
    sales_app, sales_fake = _open_fake_app(
        monkeypatch, token=MEMORY_ANALYST_TOKEN, runs={"thread-a": sales_runs},
    )
    _select(sales_app, "会话记录", "run-c300")
    assert not sales_app.exception and not sales_app.error
    assert _table_rows(sales_app) == []
    sales_text = _conflict_trace_text(sales_app)
    assert workbench_ui.INVENTORY_COMPARISON_CONFLICT_WARNING in sales_text
    assert _conflict_line("件数", "第 1 条；第 2 条") in sales_text
    assert _conflict_line("销售额", "第 1 条；第 2 条") in sales_text
    assert "B200 库存字段" not in sales_text
    assert all(method == "GET" for method, _ in sales_fake.requests)

    inventory_runs = [
        _overview_run("run-c300", sku="C300"),
        _overview_run("run-b200-a", sku="B200"),
        _overview_run(
            "run-b200-b", sku="B200",
            inventory=_inventory_for("B200", on_hand=9, reserved=4),
        ),
    ]
    inventory_app, inventory_fake = _open_fake_app(
        monkeypatch, token=MEMORY_ANALYST_TOKEN,
        runs={"thread-a": inventory_runs},
    )
    _select(inventory_app, "会话记录", "run-c300")
    assert not inventory_app.exception and not inventory_app.error
    assert _table_rows(inventory_app) == []
    inventory_text = _conflict_trace_text(inventory_app)
    assert workbench_ui.INVENTORY_COMPARISON_CONFLICT_WARNING in inventory_text
    assert _conflict_line("在库", "第 2 条；第 3 条", sku="B200") in inventory_text
    assert _conflict_line("预留", "第 2 条；第 3 条", sku="B200") in inventory_text
    assert "销售汇总字段" not in inventory_text
    assert all(method == "GET" for method, _ in inventory_fake.requests)


def test_apptest_conflict_trace_collects_all_conflicts_and_groups_duplicates(monkeypatch):
    conflicting_sales = {"order_count": 2, "units": 6, "revenue_cents": 48000}
    runs = [
        _overview_run("run-c300", sku="C300"),
        _overview_run("run-b200-a", sku="B200"),
        _overview_run(
            "run-b200-b", sku="B200",
            inventory=_inventory_for("B200", on_hand=9, reserved=4),
            sales=_sales_evidence(
                day="2026-06-02", region="华南", data=conflicting_sales,
            ),
        ),
        _overview_run(
            "run-b200-c", sku="B200",
            inventory=_inventory_for("B200", on_hand=9, reserved=4),
        ),
    ]
    app, fake = _open_fake_app(
        monkeypatch, token=MEMORY_ANALYST_TOKEN, runs={"thread-a": runs},
    )
    _select(app, "会话记录", "run-c300")
    assert not app.exception and not app.error
    assert _table_rows(app) == []
    text = _conflict_trace_text(app)
    assert workbench_ui.INVENTORY_COMPARISON_CONFLICT_WARNING in text
    assert workbench_ui.INVENTORY_CONFLICT_TRACE_TITLE in text
    assert _conflict_line("订单数", "第 1、2、4 条；第 3 条") in text
    assert _conflict_line("在库", "第 2 条；第 3、4 条", sku="B200") in text
    assert _conflict_line("预留", "第 2 条；第 3、4 条", sku="B200") in text
    assert all(method == "GET" for method, _ in fake.requests)
    for hidden in ("run-c300", "run-b200-a", "run-b200-b", "合成问题不得回显"):
        assert hidden not in text


def test_apptest_conflict_trace_reorder_resolution_eviction_and_restricted_role(monkeypatch):
    runs_a = [
        _overview_run("run-c300", sku="C300"),
        _overview_run("run-b200-a", sku="B200"),
        _overview_run(
            "run-b200-b", sku="B200",
            inventory=_inventory_for("B200", on_hand=9, reserved=2),
        ),
    ]
    runs_b = [
        _overview_run("run-b200-b2", sku="B200"),
        _overview_run(
            "run-b200-c2", sku="B200",
            inventory=_inventory_for("B200", on_hand=11, reserved=2),
        ),
        _overview_run("run-c300-b2", sku="C300"),
    ]
    app, fake = _open_fake_app(
        monkeypatch, token=MEMORY_ANALYST_TOKEN,
        runs={"thread-a": runs_a, "thread-b": runs_b},
    )
    _select(app, "当前会话", "thread-a")
    _select(app, "会话记录", "run-c300")
    assert not app.exception and not app.error
    assert _table_rows(app) == []
    text = _conflict_trace_text(app)
    assert workbench_ui.INVENTORY_CONFLICT_TRACE_TITLE in text
    assert _conflict_line("在库", "第 2 条；第 3 条", sku="B200") in text
    for hidden in ("run-c300", "run-b200-a", "run-b200-b", "合成问题不得回显"):
        assert hidden not in text

    snapshot = copy.deepcopy(fake.runs)
    before = len(fake.requests)
    _select_record(app, "run-b200-a")
    assert not app.exception and not app.error
    assert _table_rows(app) == []
    _window_after(fake, before, "thread-a")
    assert fake.runs == snapshot

    fake.runs["thread-a"] = [runs_a[2], runs_a[1], runs_a[0]]
    before = len(fake.requests)
    app.run()
    assert not app.exception and not app.error
    text = _conflict_trace_text(app)
    assert _conflict_line("在库", "第 1 条；第 2 条", sku="B200") in text
    _window_after(fake, before, "thread-a")

    fake.runs["thread-a"] = [runs_a[1], runs_a[0]]
    before = len(fake.requests)
    app.run()
    assert not app.exception and not app.error
    assert _table_rows(app) == [
        _expected_row("B200", 5, 8, "-3", "低于安全库存", [1]),
        _expected_row("C300", 10, 9, "+1", "高于安全库存", [2]),
    ]
    assert workbench_ui.INVENTORY_CONFLICT_TRACE_TITLE not in _all_text(app)
    _window_after(fake, before, "thread-a")

    before = len(fake.requests)
    _select(app, "当前会话", "thread-b")
    _select(app, "会话记录", "run-c300-b2")
    assert not app.exception and not app.error
    assert _table_rows(app) == []
    text = _conflict_trace_text(app)
    assert _conflict_line("在库", "第 1 条；第 2 条", sku="B200") in text
    assert all(method == "GET" for method, _ in fake.requests[before:])

    fake.runs["thread-b"] = [runs_b[0]]
    before = len(fake.requests)
    app.run()
    assert not app.exception and not app.error
    assert _table_rows(app) == []
    assert workbench_ui.INVENTORY_CONFLICT_TRACE_TITLE not in _all_text(app)
    _window_after(fake, before, "thread-b")

    viewer_app, viewer_fake = _open_fake_app(
        monkeypatch, token=MEMORY_VIEWER_TOKEN, runs={"thread-a": runs_a},
    )
    _select(viewer_app, "会话记录", "run-c300")
    assert not viewer_app.exception and not viewer_app.error
    assert _table_rows(viewer_app) == []
    viewer_text = _all_text(viewer_app)
    assert workbench_ui.INVENTORY_CONFLICT_TRACE_TITLE not in viewer_text
    assert workbench_ui.INVENTORY_COMPARISON_CONFLICT_WARNING not in viewer_text
    assert all(method == "GET" for method, _ in viewer_fake.requests)


def _scope_text(app) -> str:
    chunks = []
    for caption in app.caption:
        text = str(caption.value)
        if ("核验范围说明" in text or "核验不足" in text
                or "未纳入不等于零库存" in text):
            chunks.append(text)
    return "\n".join(chunks)


def _inventory_missing_overview(
    run_id: str, *, sku: str, day: str = "2026-06-02", region: str = "华南",
) -> dict:
    report = _report(run_id)
    report.update({
        "status": "partial",
        "stop_reason": "missing_evidence",
        "missing_tools": ["inventory_status"],
        "sections": [{
            "title": "销售汇总",
            "text": "销售汇总正文",
            "evidence_id": "ev-sales",
        }],
        "evidence": [
            _sales_evidence(day=day, region=region, data=dict(SOUTH_SALES)),
        ],
        "audit": [
            _ok_step("sales_summary", "ev-sales", "call-sales", "exec-sales"),
            {
                "tool": "inventory_status", "status": "failed",
                "code": "inventory_timeout", "attempt": 1,
                "evidence_id": None, "reused": False,
                "execution_key": "exec-stock", "call_id": "call-stock",
            },
            {
                "tool": "inventory_status", "status": "failed",
                "code": "inventory_timeout", "attempt": 2,
                "evidence_id": None, "reused": False,
                "execution_key": "exec-stock", "call_id": "call-stock",
            },
        ],
        "retries": 1,
        "reused_results": 0,
    })
    return report


def _contradictory_partial_overview(run_id: str, *, sku: str) -> dict:
    report = _completed_overview_report(run_id, sku=sku)
    report["status"] = "partial"
    report["missing_tools"] = ["inventory_status"]
    return report


def _bad_digest_overview(run_id: str, *, sku: str) -> dict:
    report = _completed_overview_report(run_id, sku=sku)
    report["evidence"][1]["content_hash"] = "0" * 64
    return report


def _inventory_single_timeout_overview(
    run_id: str, *, sku: str, day: str = "2026-06-02", region: str = "华南",
) -> dict:
    report = _report(run_id)
    report.update({
        "status": "partial",
        "stop_reason": "missing_evidence",
        "missing_tools": ["inventory_status"],
        "sections": [{
            "title": "销售汇总",
            "text": "销售汇总正文",
            "evidence_id": "ev-sales",
        }],
        "evidence": [
            _sales_evidence(day=day, region=region, data=dict(SOUTH_SALES)),
        ],
        "audit": [
            _ok_step("sales_summary", "ev-sales", "call-sales", "exec-sales"),
            {
                "tool": "inventory_status", "status": "failed",
                "code": "inventory_timeout", "attempt": 1,
                "evidence_id": None, "reused": False,
                "execution_key": "exec-stock", "call_id": "call-stock",
            },
        ],
        "retries": 0,
        "reused_results": 0,
    })
    return report


def _partial_missing_sales_overview(run_id: str, *, sku: str) -> dict:
    report = _report(run_id)
    report.update({
        "status": "partial",
        "stop_reason": "missing_evidence",
        "missing_tools": ["sales_summary"],
        "sections": [{
            "title": "库存快照",
            "text": "库存快照正文",
            "evidence_id": "ev-stock",
        }],
        "evidence": [_inventory_evidence(
            "ev-stock", sku=sku, data=dict(INVENTORY_DATA[sku]),
        )],
        "audit": [
            _ok_step("inventory_status", "ev-stock", "call-stock", "exec-stock"),
            {
                "tool": "sales_summary", "status": "failed",
                "code": "sql_timeout", "attempt": 1,
                "evidence_id": None, "reused": False,
                "execution_key": "exec-sales", "call_id": "call-sales",
            },
        ],
        "retries": 0,
        "reused_results": 0,
    })
    return report


def _overview_task(
    sku: str, *, day: str = "2026-06-02", region: str = "华南",
) -> dict:
    return {
        "kind": "overview", "question": "合成问题不得回显",
        "day": day, "region": region, "sku": sku,
    }


def test_scope_coverage_two_of_three_then_later_success_keeps_old_failure():
    runs = [
        _overview_run("run-b200", sku="B200"),
        _overview_run("run-c300", sku="C300"),
        _overview_run(
            "run-a100-bad", sku="A100",
            report=_inventory_missing_overview("run-a100-bad", sku="A100"),
        ),
    ]
    old_report = copy.deepcopy(runs[2]["report"])
    assert old_report["status"] == "partial"
    assert old_report["stop_reason"] == "missing_evidence"
    assert old_report["missing_tools"] == ["inventory_status"]
    assert [section["title"] for section in old_report["sections"]] == ["销售汇总"]
    assert [item["source_type"] for item in old_report["evidence"]] == ["sql"]
    assert old_report["retries"] == 1
    assert [step["status"] for step in old_report["audit"]] == [
        "ok", "failed", "failed",
    ]
    assert [step["code"] for step in old_report["audit"][1:]] == [
        "inventory_timeout", "inventory_timeout",
    ]
    summary = workbench_ui._inventory_comparison(runs, current_run_id="run-b200")
    assert summary["status"] == "ready"
    assert summary["rows"] == [
        _expected_row("B200", 5, 8, "-3", "低于安全库存", [1]),
        _expected_row("C300", 10, 9, "+1", "高于安全库存", [2]),
    ]
    assert summary["scope"] == {
        "day": "2026-06-02",
        "region": "华南",
        "trusted": 2,
        "total": 3,
        "missing": ["A100"],
        "failed": [(3, "A100", "该次库存连续超时")],
    }
    text = "\n".join(workbench_ui._inventory_scope_lines(summary))
    assert "共 3 种商品，其中有可信报告的 2 种" in text
    assert "缺少可信报告的商品：A100。" in text
    assert "未通过核验的记录（未纳入对照；本轮未筛选会话记录列表，从 1 起）：A100（第 3 条：该次库存连续超时）。" in text
    assert "未纳入不等于零库存" in text
    for hidden in (
        "run-a100-bad", "run-b200", "run-c300", "ev-sales", "ev-stock",
        "合成问题不得回显", "inventory_status",
    ):
        assert hidden not in text

    snapshot = copy.deepcopy(runs)
    runs.append(_overview_run("run-a100-ok", sku="A100"))
    later = workbench_ui._inventory_comparison(runs, current_run_id="run-b200")
    assert later["status"] == "ready"
    assert later["rows"] == [
        _expected_row("A100", 13, 10, "+3", "高于安全库存", [4]),
        _expected_row("B200", 5, 8, "-3", "低于安全库存", [1]),
        _expected_row("C300", 10, 9, "+1", "高于安全库存", [2]),
    ]
    assert later["scope"] == {
        "day": "2026-06-02",
        "region": "华南",
        "trusted": 3,
        "total": 3,
        "missing": [],
        "failed": [(3, "A100", "该次库存连续超时")],
    }
    assert runs[:3] == snapshot
    assert runs[2]["report"] == old_report
    later_text = "\n".join(workbench_ui._inventory_scope_lines(later))
    assert "共 3 种商品，其中有可信报告的 3 种" in later_text
    assert "缺少可信报告" not in later_text
    assert "A100（第 3 条：该次库存连续超时）" in later_text


def test_scope_coverage_contradictory_partial_report_is_untrusted():
    report = _contradictory_partial_overview(
        "run-a100-contradiction", sku="A100",
    )
    assert report["status"] == "partial"
    assert [item["source_type"] for item in report["evidence"]] == ["sql", "api"]
    assert [section["title"] for section in report["sections"]] == [
        "销售汇总", "库存快照",
    ]
    runs = [
        _overview_run("run-b200", sku="B200"),
        _overview_run("run-c300", sku="C300"),
        _overview_run(
            "run-a100-contradiction", sku="A100", report=report,
        ),
    ]
    summary = workbench_ui._inventory_comparison(runs, current_run_id="run-b200")
    assert summary["status"] == "ready"
    assert summary["scope"] == {
        "day": "2026-06-02",
        "region": "华南",
        "trusted": 2,
        "total": 3,
        "missing": ["A100"],
        "failed": [(3, "A100", "待核对")],
    }
    contradiction_text = "\n".join(workbench_ui._inventory_scope_lines(summary))
    assert "A100（第 3 条：待核对）" in contradiction_text
    assert "该次库存连续超时" not in contradiction_text


def test_scope_coverage_bad_digest_duplicates_and_single_trusted():
    bad_digest_runs = [
        _overview_run("run-b200", sku="B200"),
        _overview_run("run-c300", sku="C300"),
        _overview_run(
            "run-a100-bad", sku="A100",
            report=_bad_digest_overview("run-a100-bad", sku="A100"),
        ),
    ]
    bad_digest = workbench_ui._inventory_comparison(
        bad_digest_runs, current_run_id="run-c300",
    )
    assert bad_digest["scope"]["trusted"] == 2
    assert bad_digest["scope"]["total"] == 3
    assert bad_digest["scope"]["missing"] == ["A100"]
    assert bad_digest["scope"]["failed"] == [(3, "A100", "完整报告依据未通过核验")]

    duplicate_runs = [
        _overview_run("run-b200", sku="B200"),
        _overview_run("run-c300", sku="C300"),
        _overview_run(
            "run-a100-bad", sku="A100",
            report=_bad_digest_overview("run-a100-bad", sku="A100"),
        ),
        _overview_run("run-a100-ok", sku="A100"),
    ]
    duplicate = workbench_ui._inventory_comparison(
        duplicate_runs, current_run_id="run-c300",
    )
    assert duplicate["status"] == "ready"
    assert duplicate["scope"]["trusted"] == 3
    assert duplicate["scope"]["total"] == 3
    assert duplicate["scope"]["missing"] == []
    assert duplicate["scope"]["failed"] == [(3, "A100", "完整报告依据未通过核验")]
    assert duplicate["rows"][0] == _expected_row(
        "A100", 13, 10, "+3", "高于安全库存", [4],
    )
    duplicate_text = "\n".join(workbench_ui._inventory_scope_lines(duplicate))
    assert "共 3 种商品，其中有可信报告的 3 种" in duplicate_text
    assert "缺少可信报告" not in duplicate_text
    assert "不因另有未通过记录判为整种商品缺失" in duplicate_text
    assert "未通过核验的记录（未纳入对照；本轮未筛选会话记录列表，从 1 起）：A100（第 3 条：完整报告依据未通过核验）。" in duplicate_text

    single_runs = [
        _overview_run("run-b200", sku="B200"),
        _overview_run(
            "run-a100-partial", sku="A100",
            report=_inventory_missing_overview("run-a100-partial", sku="A100"),
        ),
        _overview_run(
            "run-c300-partial", sku="C300",
            report=_inventory_missing_overview("run-c300-partial", sku="C300"),
        ),
    ]
    single = workbench_ui._inventory_comparison(
        single_runs, current_run_id="run-b200",
    )
    assert single["status"] == "insufficient"
    assert "rows" not in single
    assert single["scope"] == {
        "day": "2026-06-02",
        "region": "华南",
        "trusted": 1,
        "total": 3,
        "missing": ["A100", "C300"],
        "failed": [
            (2, "A100", "该次库存连续超时"),
            (3, "C300", "该次库存连续超时"),
        ],
    }
    single_text = "\n".join(
        workbench_ui._inventory_scope_lines(single, insufficient=True),
    )
    assert "核验不足" in single_text
    assert "共 3 种商品，其中有可信报告的 1 种" in single_text
    assert "不足两个可信商品，暂不出对照表" in single_text
    assert "缺少可信报告的商品：A100、C300。" in single_text
    assert (
        "未通过核验的记录（未纳入对照；本轮未筛选会话记录列表，从 1 起）："
        "A100（第 2 条：该次库存连续超时）、C300（第 3 条：该次库存连续超时）。"
    ) in single_text

    only_one_scope = workbench_ui._inventory_comparison(
        [_overview_run("run-b200", sku="B200")], current_run_id="run-b200",
    )
    assert only_one_scope["status"] == "insufficient"
    assert "scope" not in only_one_scope
    assert workbench_ui._inventory_scope_lines(
        only_one_scope, insufficient=True,
    ) == []


def test_scope_coverage_excludes_wrong_binding_cross_scope_and_unqueried():
    no_report = {
        "run_id": "run-a100-none",
        "started_at": LATER_STARTED,
        "task": {
            "kind": "overview", "question": "合成问题不得回显",
            "day": "2026-06-02", "region": "华南", "sku": "A100",
        },
        "report": None,
    }
    runs = [
        _overview_run("run-b200", sku="B200"),
        _overview_run("run-c300", sku="C300"),
        _overview_run(
            "run-a100-mismatch", sku="A100",
            report=_completed_overview_report("other-run", sku="A100"),
        ),
        _overview_run("run-a100-cross-day", sku="A100", day="2026-06-01"),
        _overview_run("run-a100-cross-region", sku="A100", region="华东"),
        _overview_run(
            "run-a100-sales", sku="A100",
            task={
                "kind": "sales", "question": "合成问题不得回显",
                "day": "2026-06-02", "region": "华南",
            },
        ),
        no_report,
    ]
    summary = workbench_ui._inventory_comparison(runs, current_run_id="run-c300")
    assert summary["status"] == "ready"
    assert summary["rows"] == [
        _expected_row("B200", 5, 8, "-3", "低于安全库存", [1]),
        _expected_row("C300", 10, 9, "+1", "高于安全库存", [2]),
    ]
    assert summary["scope"] == {
        "day": "2026-06-02",
        "region": "华南",
        "trusted": 2,
        "total": 2,
        "missing": [],
        "failed": [],
    }
    text = "\n".join(workbench_ui._inventory_scope_lines(summary))
    assert "共 2 种商品，其中有可信报告的 2 种" in text
    assert "缺少可信报告" not in text
    assert "未通过核验的记录" not in text
    for hidden in ("run-a100-mismatch", "run-a100-none", "合成问题不得回显"):
        assert hidden not in text


def test_scope_coverage_conflict_takes_priority_over_scope_notice():
    conflicting_sales = {"order_count": 1, "units": 3, "revenue_cents": 30000}
    runs = [
        _overview_run("run-b200", sku="B200"),
        _overview_run(
            "run-c300", sku="C300",
            sales=_sales_evidence(
                day="2026-06-02", region="华南", data=conflicting_sales,
            ),
        ),
        _overview_run(
            "run-a100-partial", sku="A100",
            report=_inventory_missing_overview("run-a100-partial", sku="A100"),
        ),
    ]
    summary = workbench_ui._inventory_comparison(runs, current_run_id="run-b200")
    assert summary["status"] == "conflict"
    assert "rows" not in summary
    assert "scope" not in summary
    assert workbench_ui._inventory_scope_lines(summary) == []
    assert workbench_ui._inventory_scope_lines(summary, insufficient=True) == []


def test_scope_coverage_parses_each_candidate_once(monkeypatch):
    calls = []
    original = workbench_ui.evidence_links

    def counting(*args, **kwargs):
        calls.append(1)
        return original(*args, **kwargs)

    monkeypatch.setattr(workbench_ui, "evidence_links", counting)
    runs = [
        _overview_run("run-b200", sku="B200"),
        _overview_run("run-c300", sku="C300"),
        _overview_run(
            "run-a100-partial", sku="A100",
            report=_inventory_missing_overview("run-a100-partial", sku="A100"),
        ),
        _overview_run(
            "run-a100-bad", sku="A100",
            report=_bad_digest_overview("run-a100-bad", sku="A100"),
        ),
        _overview_run("run-a100-ok", sku="A100"),
        _overview_run("run-cross", sku="A100", region="华东"),
    ]
    summary = workbench_ui._inventory_comparison(runs, current_run_id="run-b200")
    assert summary["status"] == "ready"
    assert summary["scope"]["trusted"] == 3
    assert summary["scope"]["total"] == 3
    assert summary["scope"]["failed"] == [
        (3, "A100", "该次库存连续超时"),
        (4, "A100", "完整报告依据未通过核验"),
    ]
    assert len(calls) == 4


def test_inventory_scope_failure_reason_whitelist():
    task = _overview_task("A100")
    assert workbench_ui._inventory_scope_failure_reason(
        _inventory_missing_overview("run-a100-double", sku="A100"), task,
    ) == "该次库存连续超时"
    assert workbench_ui._inventory_scope_failure_reason(
        _inventory_single_timeout_overview("run-a100-single", sku="A100"), task,
    ) == "结果不完整"
    assert workbench_ui._inventory_scope_failure_reason(
        _bad_digest_overview("run-a100-digest", sku="A100"), task,
    ) == "完整报告依据未通过核验"
    assert workbench_ui._inventory_scope_failure_reason(
        _contradictory_partial_overview("run-a100-contradiction", sku="A100"),
        task,
    ) == "待核对"
    assert workbench_ui._inventory_scope_failure_reason(None, task) == "待核对"
    assert workbench_ui._inventory_scope_failure_reason(
        _inventory_missing_overview("run-a100-double", sku="A100"), None,
    ) == "待核对"
    malformed = _report("run-a100-malformed")
    malformed["status"] = "unknown-status"
    assert workbench_ui._inventory_scope_failure_reason(
        malformed, task,
    ) == "待核对"
    completed_missing = _completed_overview_report("run-a100-cm", sku="A100")
    completed_missing["missing_tools"] = ["inventory_status"]
    assert workbench_ui._inventory_scope_failure_reason(
        completed_missing, task,
    ) == "待核对"
    partial_other = _inventory_missing_overview("run-a100-other", sku="A100")
    partial_other["missing_tools"] = ["sales_summary"]
    partial_other["audit"] = [
        _ok_step("sales_summary", "ev-sales", "call-sales", "exec-sales"),
    ]
    assert workbench_ui._inventory_scope_failure_reason(
        partial_other, task,
    ) == "待核对"
    partial_missing_sales = _partial_missing_sales_overview(
        "run-a100-missing-sales", sku="A100",
    )
    assert workbench_ui._inventory_scope_failure_reason(
        partial_missing_sales, task,
    ) == "结果不完整"
    partial_audit_conflict = _inventory_single_timeout_overview(
        "run-a100-audit-conflict", sku="A100",
    )
    partial_audit_conflict["audit"] = [
        _ok_step("sales_summary", "ev-sales", "call-sales", "exec-sales"),
        _ok_step("inventory_status", "ev-ghost", "call-stock", "exec-stock"),
    ]
    assert workbench_ui._inventory_scope_failure_reason(
        partial_audit_conflict, task,
    ) == "待核对"
    partial_evidence_conflict = _inventory_single_timeout_overview(
        "run-a100-evidence-conflict", sku="A100",
    )
    partial_evidence_conflict["evidence"].append(_inventory_for("A100"))
    assert workbench_ui._inventory_scope_failure_reason(
        partial_evidence_conflict, task,
    ) == "待核对"
    partial_done = _inventory_missing_overview("run-a100-done", sku="A100")
    partial_done["stop_reason"] = "done"
    assert workbench_ui._inventory_scope_failure_reason(
        partial_done, task,
    ) == "待核对"
    completed_missing_evidence = _completed_overview_report(
        "run-a100-cme", sku="A100",
    )
    completed_missing_evidence["stop_reason"] = "missing_evidence"
    assert workbench_ui._inventory_scope_failure_reason(
        completed_missing_evidence, task,
    ) == "待核对"
    assert {
        workbench_ui.INVENTORY_SCOPE_REASON_TIMEOUT,
        workbench_ui.INVENTORY_SCOPE_REASON_INCOMPLETE,
        workbench_ui.INVENTORY_SCOPE_REASON_UNVERIFIED,
        workbench_ui.INVENTORY_SCOPE_REASON_REVIEW,
    } == {"该次库存连续超时", "结果不完整", "完整报告依据未通过核验", "待核对"}


def test_inventory_scope_malformed_inner_types_and_non_api_inventory_evidence():
    task = _overview_task("A100")

    bad_source = _inventory_single_timeout_overview(
        "run-a100-bad-source", sku="A100",
    )
    bad_source["evidence"][0]["source_type"] = ["api"]
    assert workbench_ui._inventory_scope_failure_reason(
        bad_source, task,
    ) == "待核对"

    bad_tool = _inventory_single_timeout_overview(
        "run-a100-bad-tool", sku="A100",
    )
    bad_tool["audit"][0]["tool"] = {"tool": "sales_summary"}
    assert workbench_ui._inventory_scope_failure_reason(
        bad_tool, task,
    ) == "待核对"

    endpoint_inventory = _inventory_single_timeout_overview(
        "run-a100-endpoint", sku="A100",
    )
    endpoint_inventory["evidence"].append({
        "source_type": "sql",
        "evidence_id": "ev-stock-endpoint",
        "endpoint": "/inventory/A100",
        "data": {},
    })
    assert workbench_ui._inventory_scope_failure_reason(
        endpoint_inventory, task,
    ) == "待核对"

    field_inventory = _inventory_single_timeout_overview(
        "run-a100-field", sku="A100",
    )
    field_inventory["evidence"].append({
        "source_type": "document",
        "evidence_id": "ev-stock-field",
        "data": {"on_hand": 18},
    })
    assert workbench_ui._inventory_scope_failure_reason(
        field_inventory, task,
    ) == "待核对"

    assert workbench_ui._inventory_scope_failure_reason(
        _inventory_missing_overview("run-a100-double", sku="A100"), task,
    ) == "该次库存连续超时"
    assert workbench_ui._inventory_scope_failure_reason(
        _inventory_single_timeout_overview("run-a100-single", sku="A100"), task,
    ) == "结果不完整"
    assert workbench_ui._inventory_scope_failure_reason(
        _partial_missing_sales_overview("run-a100-missing-sales", sku="A100"),
        task,
    ) == "结果不完整"


def test_scope_coverage_failure_reasons_positions_and_parse_once(monkeypatch):
    calls = []
    original = workbench_ui.evidence_links

    def counting(*args, **kwargs):
        calls.append(1)
        return original(*args, **kwargs)

    monkeypatch.setattr(workbench_ui, "evidence_links", counting)
    runs = [
        _overview_run("run-b200", sku="B200"),
        _overview_run("run-c300", sku="C300"),
        _overview_run(
            "run-a100-single", sku="A100",
            report=_inventory_single_timeout_overview(
                "run-a100-single", sku="A100",
            ),
        ),
        _overview_run(
            "run-a100-bad", sku="A100",
            report=_bad_digest_overview("run-a100-bad", sku="A100"),
        ),
        _overview_run(
            "run-a100-double", sku="A100",
            report=_inventory_missing_overview("run-a100-double", sku="A100"),
        ),
        _overview_run(
            "run-a100-contradiction", sku="A100",
            report=_contradictory_partial_overview(
                "run-a100-contradiction", sku="A100",
            ),
        ),
    ]
    summary = workbench_ui._inventory_comparison(runs, current_run_id="run-b200")
    assert summary["status"] == "ready"
    assert summary["scope"]["trusted"] == 2
    assert summary["scope"]["total"] == 3
    assert summary["scope"]["missing"] == ["A100"]
    assert summary["scope"]["failed"] == [
        (3, "A100", "结果不完整"),
        (4, "A100", "完整报告依据未通过核验"),
        (5, "A100", "该次库存连续超时"),
        (6, "A100", "待核对"),
    ]
    assert len(calls) == 3
    text = "\n".join(workbench_ui._inventory_scope_lines(summary))
    assert (
        "未通过核验的记录（未纳入对照；本轮未筛选会话记录列表，从 1 起）："
        "A100（第 3 条：结果不完整）、A100（第 4 条：完整报告依据未通过核验）、"
        "A100（第 5 条：该次库存连续超时）、A100（第 6 条：待核对）。"
    ) in text
    for hidden in (
        "run-a100-single", "run-a100-bad", "run-a100-double",
        "run-a100-contradiction", "ev-sales", "ev-stock",
        "合成问题不得回显", "inventory_timeout", "missing_evidence",
        "inventory_status", "0" * 64,
    ):
        assert hidden not in text


def test_apptest_scope_malformed_inner_types_review_without_leak(monkeypatch):
    bad_source = _inventory_single_timeout_overview(
        "run-a100-bad-source", sku="A100",
    )
    bad_source["evidence"][0]["source_type"] = ["api"]
    bad_tool = _inventory_single_timeout_overview(
        "run-a100-bad-tool", sku="A100",
    )
    bad_tool["audit"][0]["tool"] = {"tool": "sales_summary"}
    endpoint_inventory = _inventory_single_timeout_overview(
        "run-a100-endpoint", sku="A100",
    )
    endpoint_inventory["evidence"].append({
        "source_type": "sql",
        "evidence_id": "ev-stock-endpoint",
        "endpoint": "/inventory/A100",
        "data": {},
    })
    field_inventory = _inventory_single_timeout_overview(
        "run-a100-field", sku="A100",
    )
    field_inventory["evidence"].append({
        "source_type": "document",
        "evidence_id": "ev-stock-field",
        "data": {"on_hand": 18},
    })
    runs = [
        _overview_run("run-b200", sku="B200"),
        _overview_run("run-c300", sku="C300"),
        _overview_run("run-a100-bad-source", sku="A100", report=bad_source),
        _overview_run("run-a100-bad-tool", sku="A100", report=bad_tool),
        _overview_run("run-a100-endpoint", sku="A100", report=endpoint_inventory),
        _overview_run("run-a100-field", sku="A100", report=field_inventory),
    ]
    app, fake = _open_fake_app(
        monkeypatch, token=MEMORY_ANALYST_TOKEN,
        runs={"thread-a": runs},
    )
    _select(app, "会话记录", "run-b200")
    assert not app.exception and not app.error
    assert _table_rows(app) == [
        _expected_row("B200", 5, 8, "-3", "低于安全库存", [1]),
        _expected_row("C300", 10, 9, "+1", "高于安全库存", [2]),
    ]
    text = _scope_text(app)
    assert "共 3 种商品，其中有可信报告的 2 种" in text
    assert "缺少可信报告的商品：A100。" in text
    assert (
        "未通过核验的记录（未纳入对照；本轮未筛选会话记录列表，从 1 起）："
        "A100（第 3 条：待核对）、A100（第 4 条：待核对）、"
        "A100（第 5 条：待核对）、A100（第 6 条：待核对）。"
    ) in text
    visible = _comparison_text(app) + "\n" + text
    for leaked in (
        "['api']", "sales_summary", "{'tool'", "/inventory/A100",
        "on_hand", "ev-stock-endpoint", "ev-stock-field",
        "run-a100-bad-source", "run-a100-bad-tool",
        "run-a100-endpoint", "run-a100-field", "ev-sales",
        "合成问题不得回显",
    ):
        assert leaked not in visible
    assert all(method == "GET" for method, _ in fake.requests)


def test_apptest_scope_coverage_two_of_three_then_later_success(monkeypatch):
    runs = [
        _overview_run("run-b200", sku="B200"),
        _overview_run("run-c300", sku="C300"),
        _overview_run(
            "run-a100-bad", sku="A100",
            report=_inventory_missing_overview("run-a100-bad", sku="A100"),
        ),
    ]
    app, fake = _open_fake_app(
        monkeypatch, token=MEMORY_ANALYST_TOKEN,
        runs={"thread-a": runs},
    )
    _select(app, "会话记录", "run-b200")
    assert not app.exception and not app.error
    assert _table_rows(app) == [
        _expected_row("B200", 5, 8, "-3", "低于安全库存", [1]),
        _expected_row("C300", 10, 9, "+1", "高于安全库存", [2]),
    ]
    text = _scope_text(app)
    assert "共 3 种商品，其中有可信报告的 2 种" in text
    assert "缺少可信报告的商品：A100。" in text
    assert "A100（第 3 条：该次库存连续超时）" in text
    assert "未纳入不等于零库存" in text
    visible = _comparison_text(app) + "\n" + text
    for hidden in (
        "run-b200", "run-c300", "run-a100-bad", "ev-sales", "ev-stock",
        "合成问题不得回显", "inventory_status",
    ):
        assert hidden not in visible
    assert all(method == "GET" for method, _ in fake.requests)
    assert ("GET", "/agent/threads/thread-a/runs") in fake.requests

    snapshot = copy.deepcopy(fake.runs)
    old_report = copy.deepcopy(fake.runs["thread-a"][2]["report"])
    assert old_report["status"] == "partial"
    assert old_report["stop_reason"] == "missing_evidence"
    assert old_report["missing_tools"] == ["inventory_status"]
    assert [section["title"] for section in old_report["sections"]] == ["销售汇总"]
    assert [item["source_type"] for item in old_report["evidence"]] == ["sql"]
    assert old_report["retries"] == 1
    fake.runs["thread-a"] = runs + [_overview_run("run-a100-ok", sku="A100")]
    before = len(fake.requests)
    app.run()
    assert not app.exception and not app.error
    assert _table_rows(app) == [
        _expected_row("A100", 13, 10, "+3", "高于安全库存", [4]),
        _expected_row("B200", 5, 8, "-3", "低于安全库存", [1]),
        _expected_row("C300", 10, 9, "+1", "高于安全库存", [2]),
    ]
    later_text = _scope_text(app)
    assert "共 3 种商品，其中有可信报告的 3 种" in later_text
    assert "缺少可信报告" not in later_text
    assert "未通过核验的记录（未纳入对照；本轮未筛选会话记录列表，从 1 起）：A100（第 3 条：该次库存连续超时）。" in later_text
    assert fake.runs["thread-a"][:3] == snapshot["thread-a"]
    assert fake.runs["thread-a"][2]["report"] == old_report
    _window_after(fake, before, "thread-a")
    assert ("GET", "/agent/threads/thread-a/runs") in fake.requests[before:]


def test_apptest_scope_coverage_insufficient_duplicates_conflict_eviction_viewer(
    monkeypatch,
):
    single_runs = [
        _overview_run("run-b200", sku="B200"),
        _overview_run(
            "run-a100-partial", sku="A100",
            report=_inventory_missing_overview("run-a100-partial", sku="A100"),
        ),
        _overview_run(
            "run-c300-partial", sku="C300",
            report=_inventory_missing_overview("run-c300-partial", sku="C300"),
        ),
    ]
    single_app, single_fake = _open_fake_app(
        monkeypatch, token=MEMORY_ANALYST_TOKEN,
        runs={"thread-a": single_runs},
    )
    _select(single_app, "会话记录", "run-b200")
    assert not single_app.exception and not single_app.error
    assert _table_rows(single_app) == []
    assert workbench_ui.INVENTORY_COMPARISON_TITLE not in [
        item.value for item in single_app.subheader
    ]
    single_text = _scope_text(single_app)
    assert "核验不足" in single_text
    assert "共 3 种商品，其中有可信报告的 1 种" in single_text
    assert "缺少可信报告的商品：A100、C300。" in single_text
    assert (
        "未通过核验的记录（未纳入对照；本轮未筛选会话记录列表，从 1 起）："
        "A100（第 2 条：该次库存连续超时）、C300（第 3 条：该次库存连续超时）。"
    ) in single_text
    assert all(method == "GET" for method, _ in single_fake.requests)
    assert ("GET", "/agent/threads/thread-a/runs") in single_fake.requests

    runs_a = [
        _overview_run("run-c300", sku="C300"),
        _overview_run("run-b200", sku="B200"),
        _overview_run(
            "run-a100-bad", sku="A100",
            report=_bad_digest_overview("run-a100-bad", sku="A100"),
        ),
        _overview_run("run-a100-ok", sku="A100"),
    ]
    runs_b = [
        _overview_run("run-b200-b", sku="B200"),
        _overview_run("run-c300-b", sku="C300"),
    ]
    app, fake = _open_fake_app(
        monkeypatch, token=MEMORY_ANALYST_TOKEN,
        runs={"thread-a": runs_a, "thread-b": runs_b},
    )
    _select(app, "会话记录", "run-c300")
    assert not app.exception and not app.error
    assert _table_rows(app) == [
        _expected_row("A100", 13, 10, "+3", "高于安全库存", [4]),
        _expected_row("B200", 5, 8, "-3", "低于安全库存", [2]),
        _expected_row("C300", 10, 9, "+1", "高于安全库存", [1]),
    ]
    duplicate_text = _scope_text(app)
    assert "共 3 种商品，其中有可信报告的 3 种" in duplicate_text
    assert "缺少可信报告" not in duplicate_text
    assert "未通过核验的记录（未纳入对照；本轮未筛选会话记录列表，从 1 起）：A100（第 3 条：完整报告依据未通过核验）。" in duplicate_text
    assert all(method == "GET" for method, _ in fake.requests)
    assert ("GET", "/agent/threads/thread-a/runs") in fake.requests

    before = len(fake.requests)
    _select(app, "当前会话", "thread-b")
    assert next(box for box in app.selectbox if box.label == "当前会话").value == "thread-b"
    _select(app, "会话记录", "run-c300-b")
    assert not app.exception and not app.error
    run_box = next(box for box in app.selectbox if box.label == "会话记录")
    assert run_box.value == "run-c300-b"
    assert run_box.options == [
        workbench_ui._thread_run_label(row, runs_b) for row in runs_b
    ]
    assert _table_rows(app) == [
        _expected_row("B200", 5, 8, "-3", "低于安全库存", [1]),
        _expected_row("C300", 10, 9, "+1", "高于安全库存", [2]),
    ]
    switched_text = _scope_text(app)
    assert "共 2 种商品，其中有可信报告的 2 种" in switched_text
    assert "缺少可信报告" not in switched_text
    assert "未通过核验的记录" not in switched_text
    _window_after(fake, before, "thread-b")
    assert ("GET", "/agent/threads/thread-b/runs") in fake.requests[before:]

    fake.runs["thread-b"] = [runs_b[0]]
    before = len(fake.requests)
    app.run()
    assert not app.exception and not app.error
    assert _table_rows(app) == []
    assert workbench_ui.INVENTORY_COMPARISON_TITLE not in [
        item.value for item in app.subheader
    ]
    evicted_text = _all_text(app)
    assert "核验范围说明" not in evicted_text
    assert "核验不足" not in evicted_text
    _window_after(fake, before, "thread-b")
    assert ("GET", "/agent/threads/thread-b/runs") in fake.requests[before:]

    viewer_app, viewer_fake = _open_fake_app(
        monkeypatch, token=MEMORY_VIEWER_TOKEN, runs={"thread-a": runs_a},
    )
    _select(viewer_app, "会话记录", "run-c300")
    assert not viewer_app.exception and not viewer_app.error
    assert _table_rows(viewer_app) == []
    viewer_text = _all_text(viewer_app)
    assert "核验范围说明" not in viewer_text
    assert "核验不足" not in viewer_text
    assert workbench_ui.INVENTORY_COMPARISON_TITLE not in viewer_text
    assert all(method == "GET" for method, _ in viewer_fake.requests)
    assert ("GET", "/agent/threads/thread-a/runs") in viewer_fake.requests


def test_apptest_scope_coverage_conflict_takes_priority(monkeypatch):
    conflicting_sales = {"order_count": 1, "units": 3, "revenue_cents": 30000}
    conflict_runs = [
        _overview_run("run-c300-c", sku="C300"),
        _overview_run(
            "run-b200-c", sku="B200",
            sales=_sales_evidence(
                day="2026-06-02", region="华南", data=conflicting_sales,
            ),
        ),
        _overview_run(
            "run-a100-c", sku="A100",
            report=_inventory_missing_overview("run-a100-c", sku="A100"),
        ),
    ]
    conflict_app, conflict_fake = _open_fake_app(
        monkeypatch, token=MEMORY_ANALYST_TOKEN,
        runs={"thread-a": conflict_runs},
    )
    _select(conflict_app, "会话记录", "run-c300-c")
    assert not conflict_app.exception and not conflict_app.error
    assert _table_rows(conflict_app) == []
    conflict_text = _all_text(conflict_app)
    assert workbench_ui.INVENTORY_COMPARISON_CONFLICT_WARNING in conflict_text
    assert "核验范围说明" not in conflict_text
    assert "核验不足" not in conflict_text
    assert "未纳入不等于零库存" not in conflict_text
    assert all(method == "GET" for method, _ in conflict_fake.requests)
    assert ("GET", "/agent/threads/thread-a/runs") in conflict_fake.requests


def test_apptest_scope_coverage_failure_reasons_and_readonly(monkeypatch):
    runs = [
        _overview_run("run-b200", sku="B200"),
        _overview_run("run-c300", sku="C300"),
        _overview_run(
            "run-a100-single", sku="A100",
            report=_inventory_single_timeout_overview(
                "run-a100-single", sku="A100",
            ),
        ),
        _overview_run(
            "run-a100-bad", sku="A100",
            report=_bad_digest_overview("run-a100-bad", sku="A100"),
        ),
        _overview_run(
            "run-a100-double", sku="A100",
            report=_inventory_missing_overview("run-a100-double", sku="A100"),
        ),
        _overview_run(
            "run-a100-contradiction", sku="A100",
            report=_contradictory_partial_overview(
                "run-a100-contradiction", sku="A100",
            ),
        ),
    ]
    memories = {
        MEMORY_ANALYST_TOKEN: {
            "working": [],
            "episodic": [{"memory_id": "mem-a100", "summary": "合成记忆不得回显"}],
            "semantic": [],
        },
    }
    fake = FakeWorkbenchAPI(
        threads_enabled=True, runs={"thread-a": runs}, memories=memories,
    )
    app = _open_app(monkeypatch, fake)
    _enter_token(app, MEMORY_ANALYST_TOKEN)
    assert not app.exception and not app.error
    snapshot_runs = copy.deepcopy(fake.runs)
    snapshot_memories = copy.deepcopy(fake.memories)
    _select(app, "会话记录", "run-b200")
    assert not app.exception and not app.error
    assert _table_rows(app) == [
        _expected_row("B200", 5, 8, "-3", "低于安全库存", [1]),
        _expected_row("C300", 10, 9, "+1", "高于安全库存", [2]),
    ]
    text = _scope_text(app)
    assert "共 3 种商品，其中有可信报告的 2 种" in text
    assert "缺少可信报告的商品：A100。" in text
    assert (
        "未通过核验的记录（未纳入对照；本轮未筛选会话记录列表，从 1 起）："
        "A100（第 3 条：结果不完整）、A100（第 4 条：完整报告依据未通过核验）、"
        "A100（第 5 条：该次库存连续超时）、A100（第 6 条：待核对）。"
    ) in text
    visible = _comparison_text(app) + "\n" + text
    for hidden in (
        "run-b200", "run-c300", "run-a100-single", "run-a100-bad",
        "run-a100-double", "run-a100-contradiction",
        "ev-sales", "ev-stock", "合成问题不得回显", "合成记忆不得回显",
        "inventory_timeout", "missing_evidence", "inventory_status", "0" * 64,
    ):
        assert hidden not in visible
    assert all(method == "GET" for method, _ in fake.requests)
    assert ("GET", "/agent/threads/thread-a/runs") in fake.requests
    assert fake.runs == snapshot_runs
    assert fake.memories == snapshot_memories
    assert fake.memory_requests == []
    assert fake.context_requests == []


def test_apptest_scope_coverage_failure_reasons_reorder_eviction_switch(
    monkeypatch,
):
    runs_a = [
        _overview_run(
            "run-a100-single", sku="A100",
            report=_inventory_single_timeout_overview(
                "run-a100-single", sku="A100",
            ),
        ),
        _overview_run("run-c300", sku="C300"),
        _overview_run(
            "run-a100-double", sku="A100",
            report=_inventory_missing_overview("run-a100-double", sku="A100"),
        ),
        _overview_run("run-b200", sku="B200"),
    ]
    runs_b = [
        _overview_run("run-b200-b", sku="B200"),
        _overview_run(
            "run-a100-contradiction-b", sku="A100",
            report=_contradictory_partial_overview(
                "run-a100-contradiction-b", sku="A100",
            ),
        ),
        _overview_run("run-c300-b", sku="C300"),
    ]
    app, fake = _open_fake_app(
        monkeypatch, token=MEMORY_ANALYST_TOKEN,
        runs={"thread-a": runs_a, "thread-b": runs_b},
    )
    snapshot = copy.deepcopy(fake.runs)
    _select(app, "会话记录", "run-c300")
    assert not app.exception and not app.error
    assert _table_rows(app) == [
        _expected_row("B200", 5, 8, "-3", "低于安全库存", [4]),
        _expected_row("C300", 10, 9, "+1", "高于安全库存", [2]),
    ]
    initial_text = _scope_text(app)
    assert "共 3 种商品，其中有可信报告的 2 种" in initial_text
    assert (
        "未通过核验的记录（未纳入对照；本轮未筛选会话记录列表，从 1 起）："
        "A100（第 1 条：结果不完整）、A100（第 3 条：该次库存连续超时）。"
    ) in initial_text
    assert all(method == "GET" for method, _ in fake.requests)
    assert ("GET", "/agent/threads/thread-a/runs") in fake.requests
    assert fake.runs == snapshot
    assert fake.memory_requests == []

    fake.runs["thread-a"] = [runs_a[3], runs_a[0], runs_a[1], runs_a[2]]
    reordered_snapshot = copy.deepcopy(fake.runs)
    before = len(fake.requests)
    app.run()
    assert not app.exception and not app.error
    assert _table_rows(app) == [
        _expected_row("B200", 5, 8, "-3", "低于安全库存", [1]),
        _expected_row("C300", 10, 9, "+1", "高于安全库存", [3]),
    ]
    reordered_text = _scope_text(app)
    assert "共 3 种商品，其中有可信报告的 2 种" in reordered_text
    assert (
        "未通过核验的记录（未纳入对照；本轮未筛选会话记录列表，从 1 起）："
        "A100（第 2 条：结果不完整）、A100（第 4 条：该次库存连续超时）。"
    ) in reordered_text
    assert "A100（第 1 条" not in reordered_text
    assert "A100（第 3 条" not in reordered_text
    _window_after(fake, before, "thread-a")
    assert ("GET", "/agent/threads/thread-a/runs") in fake.requests[before:]
    assert all(method == "GET" for method, _ in fake.requests[before:])
    assert fake.runs == reordered_snapshot
    assert fake.memory_requests == []

    fake.runs["thread-a"] = [runs_a[1], runs_a[3]]
    evicted_snapshot = copy.deepcopy(fake.runs)
    before = len(fake.requests)
    app.run()
    assert not app.exception and not app.error
    assert _table_rows(app) == [
        _expected_row("B200", 5, 8, "-3", "低于安全库存", [2]),
        _expected_row("C300", 10, 9, "+1", "高于安全库存", [1]),
    ]
    evicted_text = _scope_text(app)
    assert "未通过核验的记录" not in evicted_text
    assert "缺少可信报告" not in evicted_text
    assert "共 2 种商品，其中有可信报告的 2 种" in evicted_text
    _window_after(fake, before, "thread-a")
    assert ("GET", "/agent/threads/thread-a/runs") in fake.requests[before:]
    assert fake.runs == evicted_snapshot
    assert fake.memory_requests == []

    session_box = next(
        box for box in app.selectbox if box.label == "当前会话"
    )
    assert session_box.value == "thread-a"
    run_box = next(box for box in app.selectbox if box.label == "会话记录")
    assert run_box.value == "run-c300"
    assert run_box.options == [
        workbench_ui._thread_run_label(row, [runs_a[1], runs_a[3]])
        for row in [runs_a[1], runs_a[3]]
    ]
    before = len(fake.requests)
    _select(app, "当前会话", "thread-b")
    assert next(
        box for box in app.selectbox if box.label == "当前会话"
    ).value == "thread-b"
    switched_run_box = next(
        box for box in app.selectbox if box.label == "会话记录"
    )
    assert switched_run_box.options == [
        workbench_ui._thread_run_label(row, runs_b) for row in runs_b
    ]
    _select(app, "会话记录", "run-c300-b")
    assert not app.exception and not app.error
    run_box = next(box for box in app.selectbox if box.label == "会话记录")
    assert run_box.value == "run-c300-b"
    assert run_box.options == [
        workbench_ui._thread_run_label(row, runs_b) for row in runs_b
    ]
    switched_text = _scope_text(app)
    assert "共 3 种商品，其中有可信报告的 2 种" in switched_text
    assert (
        "未通过核验的记录（未纳入对照；本轮未筛选会话记录列表，从 1 起）："
        "A100（第 2 条：待核对）。"
    ) in switched_text
    assert "该次库存连续超时" not in switched_text
    assert "结果不完整" not in switched_text
    assert "A100（第 1 条" not in switched_text
    assert "A100（第 3 条" not in switched_text
    assert [
        entry for entry in fake.requests[before:]
        if entry == ("GET", "/agent/threads/thread-b/runs")
    ]
    _window_after(fake, before, "thread-b")
    assert all(method == "GET" for method, _ in fake.requests[before:])
    assert fake.runs == evicted_snapshot
    assert fake.memory_requests == []


def test_apptest_scope_coverage_failure_reasons_single_timeout(monkeypatch):
    single_runs = [
        _overview_run("run-b200", sku="B200"),
        _overview_run(
            "run-a100-single", sku="A100",
            report=_inventory_single_timeout_overview(
                "run-a100-single", sku="A100",
            ),
        ),
        _overview_run(
            "run-c300-double", sku="C300",
            report=_inventory_missing_overview("run-c300-double", sku="C300"),
        ),
    ]
    single_app, single_fake = _open_fake_app(
        monkeypatch, token=MEMORY_ANALYST_TOKEN,
        runs={"thread-a": single_runs},
    )
    _select(single_app, "会话记录", "run-b200")
    assert not single_app.exception and not single_app.error
    assert _table_rows(single_app) == []
    assert workbench_ui.INVENTORY_COMPARISON_TITLE not in [
        item.value for item in single_app.subheader
    ]
    single_text = _scope_text(single_app)
    assert "核验不足" in single_text
    assert "共 3 种商品，其中有可信报告的 1 种" in single_text
    assert "缺少可信报告的商品：A100、C300。" in single_text
    assert (
        "未通过核验的记录（未纳入对照；本轮未筛选会话记录列表，从 1 起）："
        "A100（第 2 条：结果不完整）、C300（第 3 条：该次库存连续超时）。"
    ) in single_text
    assert all(method == "GET" for method, _ in single_fake.requests)
    assert ("GET", "/agent/threads/thread-a/runs") in single_fake.requests
    assert single_fake.memory_requests == []


def test_apptest_scope_coverage_failure_reasons_conflict_priority(monkeypatch):
    conflict_runs = [
        _overview_run("run-b200-c", sku="B200"),
        _overview_run(
            "run-c300-c", sku="C300",
            sales=_sales_evidence(
                day="2026-06-02", region="华南",
                data={"order_count": 1, "units": 3, "revenue_cents": 30000},
            ),
        ),
        _overview_run(
            "run-a100-c", sku="A100",
            report=_inventory_single_timeout_overview("run-a100-c", sku="A100"),
        ),
    ]
    conflict_app, conflict_fake = _open_fake_app(
        monkeypatch, token=MEMORY_ANALYST_TOKEN,
        runs={"thread-a": conflict_runs},
    )
    _select(conflict_app, "会话记录", "run-b200-c")
    assert not conflict_app.exception and not conflict_app.error
    conflict_text = _all_text(conflict_app)
    assert workbench_ui.INVENTORY_COMPARISON_CONFLICT_WARNING in conflict_text
    assert "核验范围说明" not in conflict_text
    assert "未通过核验的记录" not in conflict_text
    assert "结果不完整" not in conflict_text
    assert all(method == "GET" for method, _ in conflict_fake.requests)
    assert ("GET", "/agent/threads/thread-a/runs") in conflict_fake.requests
    assert conflict_fake.memory_requests == []


def test_apptest_scope_coverage_failure_reasons_viewer_hidden(monkeypatch):
    runs_a = [
        _overview_run(
            "run-a100-single", sku="A100",
            report=_inventory_single_timeout_overview(
                "run-a100-single", sku="A100",
            ),
        ),
        _overview_run("run-c300", sku="C300"),
        _overview_run(
            "run-a100-double", sku="A100",
            report=_inventory_missing_overview("run-a100-double", sku="A100"),
        ),
        _overview_run("run-b200", sku="B200"),
    ]
    viewer_app, viewer_fake = _open_fake_app(
        monkeypatch, token=MEMORY_VIEWER_TOKEN,
        runs={"thread-a": runs_a},
    )
    _select(viewer_app, "会话记录", "run-c300")
    assert not viewer_app.exception and not viewer_app.error
    assert _table_rows(viewer_app) == []
    viewer_text = _all_text(viewer_app)
    assert "核验范围说明" not in viewer_text
    assert "核验不足" not in viewer_text
    assert "未通过核验的记录" not in viewer_text
    assert "该次库存连续超时" not in viewer_text
    assert all(method == "GET" for method, _ in viewer_fake.requests)
    assert ("GET", "/agent/threads/thread-a/runs") in viewer_fake.requests
    assert viewer_fake.memory_requests == []
