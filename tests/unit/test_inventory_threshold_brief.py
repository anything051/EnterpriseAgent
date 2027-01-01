"""EA-107: read-only low-safety-stock brief beside the inventory comparison table."""

from __future__ import annotations

import copy

from enterprise_rag.apps.enterprise_agent import ui as workbench_ui

from test_inventory_snapshot_comparison import (
    SNAPSHOT_NAME,
    _comparison_text,
    _expected_row,
    _inventory_for,
    _inventory_missing_overview,
    _open_fake_app,
    _overview_run,
    _scope_text,
    _table_rows,
)
from test_same_scope_history import _sales_evidence, _window_after
from test_workbench_api import _all_text, _select
from test_workbench_memory import (
    ANALYST_TOKEN as MEMORY_ANALYST_TOKEN,
    VIEWER_TOKEN as MEMORY_VIEWER_TOKEN,
)

SOUTH_DAY = "2026-06-02"
SOUTH_REGION = "华南"
EA104_A100 = {
    "sku": "A100", "snapshot": SNAPSHOT_NAME,
    "on_hand": 18, "reserved": 5, "safety_stock": 10,
}
EA104_B200 = {
    "sku": "B200", "snapshot": SNAPSHOT_NAME,
    "on_hand": 7, "reserved": 2, "safety_stock": 8,
}
EA104_C300 = {
    "sku": "C300", "snapshot": SNAPSHOT_NAME,
    "on_hand": 11, "reserved": 1, "safety_stock": 9,
}


def _brief_text(app) -> str:
    return "\n".join(
        str(caption.value) for caption in app.caption
        if "低于安全库存归纳" in str(caption.value)
        or "归纳边界" in str(caption.value)
    )


def _assert_no_brief(app) -> None:
    text = _all_text(app)
    assert "低于安全库存归纳" not in text
    assert "归纳边界" not in text


def _inventory_run(
    run_id: str, sku: str, *, data: dict | None = None, **kwargs,
) -> dict:
    if data is None:
        data = {"A100": EA104_A100, "B200": EA104_B200, "C300": EA104_C300}[sku]
    if "sku" in data:
        assert data["sku"] == sku
    overrides = {
        key: value for key, value in data.items() if key != "sku"
    }
    return _overview_run(
        run_id, sku=sku, day=SOUTH_DAY, region=SOUTH_REGION,
        inventory=_inventory_for(sku, **overrides), **kwargs,
    )


def test_apptest_brief_lists_multiple_low_items_in_fixed_order_with_duplicates(
    monkeypatch,
):
    runs = [
        _inventory_run("run-c300", "C300"),
        _inventory_run(
            "run-a100", "A100",
            data={**EA104_A100, "safety_stock": 17},
        ),
        _inventory_run("run-b200-a", "B200"),
        _inventory_run("run-b200-b", "B200"),
    ]
    app, fake = _open_fake_app(
        monkeypatch, token=MEMORY_ANALYST_TOKEN, runs={"thread-a": runs},
    )
    before = len(fake.requests)
    _select(app, "会话记录", "run-c300")
    assert not app.exception and not app.error

    assert _table_rows(app) == [
        _expected_row("A100", 13, 17, "-4", "低于安全库存", [2]),
        _expected_row("B200", 5, 8, "-3", "低于安全库存", [3, 4]),
        _expected_row("C300", 10, 9, "+1", "高于安全库存", [1]),
    ]
    brief = _brief_text(app)
    assert "低于项数/已核验商品数 = 2/3" in brief
    assert (
        "低于项（按固定顺序）：A100（差额 -4，来源第 2 条）、"
        "B200（差额 -3，来源第 3、4 条）。"
    ) in brief
    assert "等于安全库存（单独辨别，不计入低于）：无。" in brief
    assert "未核验商品不参与本归纳，不推断其达标。" in brief
    assert "不合计不同商品缺口" in brief
    assert "不按区域或销售归因" in brief
    assert "不提供采购数量" in brief
    assert "不暗示实时缺货" in brief
    assert "本归纳只读" in brief
    assert "A100、B200、C300" not in brief
    _window_after(fake, before, "thread-a")
    assert all(method == "GET" for method, _ in fake.requests)


def test_apptest_brief_equal_and_no_low_with_missing_evidence(monkeypatch):
    runs = [
        _inventory_run("run-c300", "C300"),
        _inventory_run(
            "run-a100", "A100",
            data={**EA104_A100, "safety_stock": 13},
        ),
        _overview_run(
            "run-b200-missing", sku="B200",
            report=_inventory_missing_overview("run-b200-missing", sku="B200"),
        ),
    ]
    app, fake = _open_fake_app(
        monkeypatch, token=MEMORY_ANALYST_TOKEN, runs={"thread-a": runs},
    )
    before = len(fake.requests)
    _select(app, "会话记录", "run-c300")
    assert not app.exception and not app.error

    assert _table_rows(app) == [
        _expected_row("A100", 13, 13, "0", "等于安全库存", [2]),
        _expected_row("C300", 10, 9, "+1", "高于安全库存", [1]),
    ]
    brief = _brief_text(app)
    assert "低于项数/已核验商品数 = 0/2" in brief
    assert "低于项（按固定顺序）：无。" in brief
    assert (
        "等于安全库存（单独辨别，不计入低于）："
        "A100（差额 0，来源第 2 条）。"
    ) in brief
    assert (
        "未核验商品不参与本归纳（缺少可信报告：B200），不推断其达标。"
    ) in brief
    assert "B200" not in brief.replace("缺少可信报告：B200", "")
    scope = _scope_text(app)
    assert "共 3 种商品，其中有可信报告的 2 种" in scope
    assert "缺少可信报告的商品：B200。" in scope
    _window_after(fake, before, "thread-a")
    assert all(method == "GET" for method, _ in fake.requests)


def test_apptest_brief_hidden_on_conflict_insufficient_unavailable_and_viewer(
    monkeypatch,
):
    conflict_sales = {"order_count": 1, "units": 3, "revenue_cents": 30000}
    sales_conflict_runs = [
        _inventory_run("run-c300", "C300"),
        _overview_run(
            "run-b200", sku="B200",
            sales=_sales_evidence(
                day=SOUTH_DAY, region=SOUTH_REGION, data=conflict_sales,
            ),
        ),
    ]
    conflict_app, conflict_fake = _open_fake_app(
        monkeypatch, token=MEMORY_ANALYST_TOKEN,
        runs={"thread-a": sales_conflict_runs},
    )
    _select(conflict_app, "会话记录", "run-c300")
    assert not conflict_app.exception and not conflict_app.error
    assert _table_rows(conflict_app) == []
    _assert_no_brief(conflict_app)
    assert all(method == "GET" for method, _ in conflict_fake.requests)

    inventory_conflict_runs = [
        _inventory_run("run-c300", "C300"),
        _inventory_run("run-b200-a", "B200"),
        _inventory_run(
            "run-b200-b", "B200",
            data={**EA104_B200, "on_hand": 9},
        ),
    ]
    inventory_app, inventory_fake = _open_fake_app(
        monkeypatch, token=MEMORY_ANALYST_TOKEN,
        runs={"thread-a": inventory_conflict_runs},
    )
    _select(inventory_app, "会话记录", "run-c300")
    assert not inventory_app.exception and not inventory_app.error
    assert _table_rows(inventory_app) == []
    _assert_no_brief(inventory_app)
    assert all(method == "GET" for method, _ in inventory_fake.requests)

    insufficient_runs = [
        _inventory_run("run-c300", "C300"),
        _overview_run(
            "run-a100-missing", sku="A100",
            report=_inventory_missing_overview("run-a100-missing", sku="A100"),
        ),
    ]
    insufficient_app, insufficient_fake = _open_fake_app(
        monkeypatch, token=MEMORY_ANALYST_TOKEN,
        runs={"thread-a": insufficient_runs},
    )
    _select(insufficient_app, "会话记录", "run-c300")
    assert not insufficient_app.exception and not insufficient_app.error
    assert _table_rows(insufficient_app) == []
    _assert_no_brief(insufficient_app)
    assert "核验不足" in _all_text(insufficient_app)
    assert all(method == "GET" for method, _ in insufficient_fake.requests)

    unavailable_runs = [
        _overview_run(
            "run-current-missing", sku="C300",
            report=_inventory_missing_overview("run-current-missing", sku="C300"),
        ),
        _inventory_run("run-b200", "B200"),
    ]
    unavailable_app, unavailable_fake = _open_fake_app(
        monkeypatch, token=MEMORY_ANALYST_TOKEN,
        runs={"thread-a": unavailable_runs},
    )
    _select(unavailable_app, "会话记录", "run-current-missing")
    assert not unavailable_app.exception and not unavailable_app.error
    assert _table_rows(unavailable_app) == []
    _assert_no_brief(unavailable_app)
    assert all(method == "GET" for method, _ in unavailable_fake.requests)

    viewer_app, viewer_fake = _open_fake_app(
        monkeypatch, token=MEMORY_VIEWER_TOKEN,
        runs={"thread-a": [
            _inventory_run("run-c300", "C300"),
            _inventory_run("run-b200", "B200"),
        ]},
    )
    _select(viewer_app, "会话记录", "run-c300")
    assert not viewer_app.exception and not viewer_app.error
    assert _table_rows(viewer_app) == []
    _assert_no_brief(viewer_app)
    assert all(method == "GET" for method, _ in viewer_fake.requests)


def test_apptest_brief_reorder_eviction_switch_and_read_only(monkeypatch):
    runs_a = [
        _inventory_run("run-c300", "C300"),
        _inventory_run("run-b200", "B200"),
    ]
    runs_b = [
        _inventory_run(
            "run-a100-b", "A100",
            data={**EA104_A100, "safety_stock": 17},
        ),
        _inventory_run("run-b200-b", "B200"),
        _inventory_run("run-c300-b", "C300"),
    ]
    app, fake = _open_fake_app(
        monkeypatch, token=MEMORY_ANALYST_TOKEN,
        runs={"thread-a": runs_a, "thread-b": runs_b},
    )
    _select(app, "当前会话", "thread-a")
    _select(app, "会话记录", "run-c300")
    assert not app.exception and not app.error
    assert next(box for box in app.selectbox if box.label == "当前会话").value == "thread-a"
    assert next(box for box in app.selectbox if box.label == "会话记录").value == "run-c300"
    assert "低于项数/已核验商品数 = 1/2" in _brief_text(app)
    assert "B200（差额 -3，来源第 2 条）" in _brief_text(app)

    snapshot = copy.deepcopy(fake.runs)
    fake.runs["thread-a"] = [runs_a[1], runs_a[0]]
    before = len(fake.requests)
    app.run()
    assert not app.exception and not app.error
    brief = _brief_text(app)
    assert "低于项数/已核验商品数 = 1/2" in brief
    assert "B200（差额 -3，来源第 1 条）" in brief
    _window_after(fake, before, "thread-a")
    assert next(box for box in app.selectbox if box.label == "会话记录").value == "run-c300"
    runs_paths = [
        path for _, path in fake.requests[before:] if path.endswith("/runs")
    ]
    assert runs_paths and set(runs_paths) == {"/agent/threads/thread-a/runs"}

    fake.runs["thread-a"] = [runs_a[0]]
    before = len(fake.requests)
    app.run()
    assert not app.exception and not app.error
    _assert_no_brief(app)
    _window_after(fake, before, "thread-a")
    assert next(box for box in app.selectbox if box.label == "会话记录").value == "run-c300"
    runs_paths = [
        path for _, path in fake.requests[before:] if path.endswith("/runs")
    ]
    assert runs_paths and set(runs_paths) == {"/agent/threads/thread-a/runs"}

    fake.runs = copy.deepcopy(snapshot)
    before = len(fake.requests)
    _select(app, "当前会话", "thread-b")
    _select(app, "会话记录", "run-c300-b")
    assert not app.exception and not app.error
    assert next(box for box in app.selectbox if box.label == "当前会话").value == "thread-b"
    assert next(box for box in app.selectbox if box.label == "会话记录").value == "run-c300-b"
    brief = _brief_text(app)
    assert "低于项数/已核验商品数 = 2/3" in brief
    assert (
        "低于项（按固定顺序）：A100（差额 -4，来源第 1 条）、"
        "B200（差额 -3，来源第 2 条）。"
    ) in brief
    _window_after(fake, before, "thread-b")
    runs_paths = [
        path for _, path in fake.requests[before:] if path.endswith("/runs")
    ]
    assert runs_paths and set(runs_paths) == {"/agent/threads/thread-b/runs"}
    assert all(method == "GET" for method, _ in fake.requests)


def test_brief_reuses_same_parsed_records_without_extra_parses(monkeypatch):
    calls = []
    original = workbench_ui.evidence_links

    def counting(*args, **kwargs):
        calls.append(1)
        return original(*args, **kwargs)

    monkeypatch.setattr(workbench_ui, "evidence_links", counting)
    runs = [
        _inventory_run("run-secret-c300", "C300"),
        _inventory_run("run-secret-b200", "B200"),
    ]
    calls.clear()
    summary = workbench_ui._inventory_comparison(
        runs, current_run_id="run-secret-c300",
    )
    assert summary["status"] == "ready"
    assert len(calls) == 2
    lines = workbench_ui._inventory_threshold_brief_lines(summary)
    assert "低于项数/已核验商品数 = 1/2" in lines[0]
    assert len(calls) == 2


def test_apptest_brief_does_not_leak_ids_and_stays_read_only(monkeypatch):
    runs = [
        _inventory_run("run-secret-c300", "C300"),
        _inventory_run("run-secret-b200", "B200"),
    ]
    app, fake = _open_fake_app(
        monkeypatch, token=MEMORY_ANALYST_TOKEN, runs={"thread-a": runs},
    )
    before = len(fake.requests)
    _select(app, "会话记录", "run-secret-c300")
    assert not app.exception and not app.error
    brief = _brief_text(app)
    assert "低于项数/已核验商品数 = 1/2" in brief
    rendered = _comparison_text(app) + "\n" + brief
    for hidden in (
        "run-secret-c300", "run-secret-b200", "ev-sales", "ev-stock",
        "call-sales", "exec-sales", "call-stock", "exec-stock",
        "合成问题不得回显",
    ):
        assert hidden not in rendered
    _window_after(fake, before, "thread-a")
    assert all(method == "GET" for method, _ in fake.requests)


def test_apptest_brief_follows_ea104_two_of_three_to_three_of_three(
    monkeypatch,
):
    partial_a100 = _overview_run(
        "run-a100-partial", sku="A100",
        report=_inventory_missing_overview("run-a100-partial", sku="A100"),
    )
    b200 = _inventory_run("run-b200", "B200")
    c300 = _inventory_run("run-c300", "C300")
    a100_ok = _inventory_run("run-a100-ok", "A100")
    runs_three = [partial_a100, c300, b200]
    app, fake = _open_fake_app(
        monkeypatch, token=MEMORY_ANALYST_TOKEN,
        runs={"thread-a": runs_three},
    )
    _select(app, "会话记录", "run-b200")
    assert not app.exception and not app.error
    assert _table_rows(app) == [
        _expected_row("B200", 5, 8, "-3", "低于安全库存", [3]),
        _expected_row("C300", 10, 9, "+1", "高于安全库存", [2]),
    ]
    brief_three = _brief_text(app)
    assert "低于项数/已核验商品数 = 1/2" in brief_three
    assert "低于项（按固定顺序）：B200（差额 -3，来源第 3 条）。" in brief_three
    assert (
        "未核验商品不参与本归纳（缺少可信报告：A100），不推断其达标。"
    ) in brief_three
    scope_three = _scope_text(app)
    assert "共 3 种商品，其中有可信报告的 2 种" in scope_three
    assert "缺少可信报告的商品：A100。" in scope_three
    assert "A100（第 1 条：该次库存连续超时）" in scope_three

    fake.runs["thread-a"] = [a100_ok, partial_a100, c300, b200]
    before = len(fake.requests)
    app.run()
    assert not app.exception and not app.error
    assert _table_rows(app) == [
        _expected_row("A100", 13, 10, "+3", "高于安全库存", [1]),
        _expected_row("B200", 5, 8, "-3", "低于安全库存", [4]),
        _expected_row("C300", 10, 9, "+1", "高于安全库存", [3]),
    ]
    brief_four = _brief_text(app)
    assert "低于项数/已核验商品数 = 1/3" in brief_four
    assert "低于项（按固定顺序）：B200（差额 -3，来源第 4 条）。" in brief_four
    assert "A100（差额" not in brief_four
    assert "未核验商品不参与本归纳，不推断其达标。" in brief_four
    scope_four = _scope_text(app)
    assert "共 3 种商品，其中有可信报告的 3 种" in scope_four
    assert "A100（第 2 条：该次库存连续超时）" in scope_four
    assert "共 4 种" not in scope_four
    _window_after(fake, before, "thread-a")
    assert all(method == "GET" for method, _ in fake.requests)
