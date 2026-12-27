"""EA-049: fixed-snapshot inventory safety-stock comparison in the workbench."""

from __future__ import annotations

import json
from pathlib import Path
import re

import pytest

from enterprise_rag.apps.enterprise_agent import ui as workbench_ui
from enterprise_rag.apps.enterprise_agent.contracts import InventoryData
from enterprise_rag.apps.enterprise_agent.tools import content_digest

from test_workbench_evidence import (
    ANALYST_TOKEN,
    FakeWorkbenchAPI,
    _expander_text,
    _json_objects,
    _open_app,
    _rendered_text,
    _report,
    _select_call,
)

ROOT = Path(__file__).resolve().parents[2]
INVENTORY_JSON = ROOT / "data/enterprise_agent/demo/inventory.json"
SNAPSHOT_SQL = ROOT / "migrations/enterprise_agent/005_business_snapshot.sql"
SNAPSHOT = "qh-2026-06-v1"
DIFFERENCE_KEY = "安全库存差额（可用量−安全库存）"
ROW_RE = re.compile(
    r"\('([^']+)',\s*'([^']+)',\s*'([^']+)',\s*'([^']+)',\s*(\d+),\s*(\d+),\s*'([^']+)'\)"
)
_UNSET = object()


def _api_item(
    sku: str = "C300",
    *,
    on_hand=11,
    reserved=1,
    safety_stock=9,
    evidence_id: str = "ev-stock",
    snapshot: str = SNAPSHOT,
    outer_snapshot: str | None = None,
    endpoint: str | None = None,
    data=_UNSET,
    content_hash=_UNSET,
) -> dict:
    if data is _UNSET:
        data = {
            "sku": sku,
            "snapshot": snapshot,
            "on_hand": on_hand,
            "reserved": reserved,
            "safety_stock": safety_stock,
        }
    item = {
        "source_type": "api",
        "evidence_id": evidence_id,
        "snapshot": snapshot if outer_snapshot is None else outer_snapshot,
        "endpoint": f"/inventory/{sku}" if endpoint is None else endpoint,
        "data": data,
    }
    if content_hash is not _UNSET:
        item["content_hash"] = content_hash
    else:
        try:
            item["content_hash"] = content_digest(InventoryData.model_validate(data))
        except Exception:
            pass
    return item


def _sales_item(
    *,
    evidence_id: str = "ev-sales",
    day: str = "2026-06-02",
    region: str = "华南",
    order_count: int = 1,
    units: int = 6,
    revenue_cents: int = 48000,
) -> dict:
    return {
        "source_type": "sql",
        "evidence_id": evidence_id,
        "snapshot": SNAPSHOT,
        "query_id": "daily_sales_v1",
        "parameters": {"day": day, "region": region},
        "data": {
            "order_count": order_count,
            "units": units,
            "revenue_cents": revenue_cents,
        },
    }


def _audit(tool: str = "inventory_status", *, evidence_id: str = "ev-stock",
           status: str = "ok") -> dict:
    return {
        "tool": tool,
        "status": status,
        "code": "ok" if status == "ok" else "inventory_timeout",
        "elapsed_ms": 1.0,
        "evidence_id": evidence_id,
    }


def _section(title: str, evidence_id: str, text: str = "合成报告章节") -> dict:
    return {"title": title, "text": text, "evidence_id": evidence_id}


def _seed_inventory() -> dict[str, dict]:
    payload = json.loads(INVENTORY_JSON.read_text(encoding="utf-8"))
    assert payload["snapshot"] == SNAPSHOT
    return {item["sku"]: item for item in payload["items"]}


def _seed_sales() -> list[dict]:
    text = SNAPSHOT_SQL.read_text(encoding="utf-8")
    rows = []
    for match in ROW_RE.finditer(text):
        order_id, day, region, sku, units, price, snapshot = match.groups()
        rows.append({
            "order_id": order_id,
            "day": day,
            "region": region,
            "sku": sku,
            "units": int(units),
            "unit_price_cents": int(price),
            "snapshot": snapshot,
        })
    assert rows
    return rows


def _aggregate_sales(rows: list[dict], day: str, region: str) -> dict:
    matched = [
        row for row in rows
        if row["day"] == day and row["region"] == region and row["snapshot"] == SNAPSHOT
    ]
    return {
        "order_count": len(matched),
        "units": sum(row["units"] for row in matched),
        "revenue_cents": sum(row["units"] * row["unit_price_cents"] for row in matched),
    }


def _visible_text(app) -> str:
    chunks = [_rendered_text(app)]
    chunks.extend(_expander_text(expander) for expander in app.expander)
    return "\n".join(chunks)


def _all_json_objects(app) -> list[dict]:
    objects = list(_json_objects(app))
    for expander in app.expander:
        for element in getattr(expander, "json", []):
            value = element.value
            if isinstance(value, str):
                try:
                    value = json.loads(value)
                except ValueError:
                    continue
            if isinstance(value, dict):
                objects.append(value)
    return objects


def _threshold_payload(app, sku: str) -> dict | None:
    for item in _all_json_objects(app):
        business = item.get("业务数据")
        if not isinstance(business, dict):
            continue
        summary = business.get("安全库存对比")
        if isinstance(summary, dict) and summary.get("SKU") == sku:
            return summary
    return None


def _block_text(block) -> str:
    chunks = []
    for attribute in ("caption", "markdown", "text", "warning", "info", "error", "json"):
        for element in getattr(block, attribute, []):
            value = getattr(element, "value", None)
            if value is not None:
                chunks.append(str(value))
    return "\n".join(chunks)


def _section_blocks(app) -> list:
    return [
        block for block in app.container
        if any(
            caption.value.startswith("关联工具调用：")
            or caption.value.startswith("未匹配到唯一工具调用：")
            for caption in block.caption
        )
    ]


def _call_entry_block(app):
    return next(
        block for block in app.container
        if any(markdown.value.startswith("**第 ") for markdown in block.markdown)
    )


def _select_history(app, run_id: str):
    next(box for box in app.selectbox if box.label == "会话记录").select(run_id).run()


def test_seed_points_reconcile_c300_b200_and_keep_sales_independent():
    inventory = _seed_inventory()
    assert inventory["C300"] == {"sku": "C300", "on_hand": 11, "reserved": 1, "safety_stock": 9}
    assert inventory["B200"] == {"sku": "B200", "on_hand": 7, "reserved": 2, "safety_stock": 8}

    c300 = workbench_ui._inventory_threshold_summary(
        _api_item(**inventory["C300"]), verified=True
    )
    b200 = workbench_ui._inventory_threshold_summary(
        _api_item(**inventory["B200"]), verified=True
    )
    assert c300 == {
        "SKU": "C300",
        "固定快照": SNAPSHOT,
        "可用量": 10,
        "安全库存": 9,
        DIFFERENCE_KEY: 1,
        "阈值对比": "高于",
    }
    assert b200 == {
        "SKU": "B200",
        "固定快照": SNAPSHOT,
        "可用量": 5,
        "安全库存": 8,
        DIFFERENCE_KEY: -3,
        "阈值对比": "低于",
    }

    rows = _seed_sales()
    assert _aggregate_sales(rows, "2026-06-01", "华东") == {
        "order_count": 2,
        "units": 12,
        "revenue_cents": 145000,
    }
    assert _aggregate_sales(rows, "2026-06-02", "华南") == {
        "order_count": 1,
        "units": 6,
        "revenue_cents": 48000,
    }


@pytest.mark.parametrize(
    ("on_hand", "reserved", "safety_stock", "available", "difference", "comparison"),
    [
        (10, 3, 7, 7, 0, "等于"),
        (5, 9, 2, 0, -2, "低于"),
        (3, 9, 0, 0, 0, "等于"),
    ],
)
def test_equal_and_over_reserved_quantities_use_floored_availability(
    on_hand, reserved, safety_stock, available, difference, comparison,
):
    summary = workbench_ui._inventory_threshold_summary(
        _api_item(on_hand=on_hand, reserved=reserved, safety_stock=safety_stock),
        verified=True,
    )
    assert summary is not None
    assert summary["可用量"] == available
    assert summary[DIFFERENCE_KEY] == difference
    assert summary["阈值对比"] == comparison


@pytest.mark.parametrize(
    "change",
    [
        {"data": None},
        {"data": {"sku": "C300", "snapshot": SNAPSHOT, "on_hand": 10, "safety_stock": 9}},
        {"data": {"sku": "C300", "snapshot": SNAPSHOT, "on_hand": 10, "reserved": -1, "safety_stock": 9}},
        {"data": {"sku": "C300", "snapshot": SNAPSHOT, "on_hand": True, "reserved": 1, "safety_stock": 9}},
        {"data": {"sku": "C300", "snapshot": SNAPSHOT, "on_hand": 10, "reserved": 1, "safety_stock": "9"}},
        {"data": {"sku": "C300", "snapshot": SNAPSHOT, "on_hand": 100001, "reserved": 1, "safety_stock": 9}},
        {"data": {"sku": "", "snapshot": SNAPSHOT, "on_hand": 10, "reserved": 1, "safety_stock": 9}},
        {"endpoint": "/inventory/B200"},
        {"endpoint": "not-an-inventory-endpoint"},
        {"snapshot": "other-snapshot"},
        {"data": {"sku": "C300", "snapshot": "other-snapshot", "on_hand": 10, "reserved": 1, "safety_stock": 9}},
        {
            "snapshot": "other-snapshot",
            "data": {"sku": "C300", "snapshot": "other-snapshot", "on_hand": 11, "reserved": 1, "safety_stock": 9},
        },
        {
            "endpoint": "/inventory/Z999",
            "data": {"sku": "Z999", "snapshot": SNAPSHOT, "on_hand": 11, "reserved": 1, "safety_stock": 9},
        },
        {"endpoint": "https://evil.example/inventory/C300"},
        {"endpoint": "//evil.example/inventory/C300"},
        {"endpoint": "/inventory/C300?token=hidden"},
        {"endpoint": "/inventory/C300#fragment"},
        {"endpoint": "/inventory/C300/"},
        {"endpoint": "inventory/C300"},
        {"endpoint": "/Inventory/C300"},
        {"endpoint": None},
        {"endpoint": 123},
        {"data": {"sku": "a100", "snapshot": SNAPSHOT, "on_hand": 11, "reserved": 1, "safety_stock": 9}},
        {
            "data": {
                "sku": "C300", "snapshot": SNAPSHOT, "on_hand": 11, "reserved": 1,
                "safety_stock": 9, "extra": 1,
            },
        },
        {"data": []},
        {"data": "not-a-dict"},
    ],
)
def test_invalid_or_mismatched_inventory_has_no_affirmative_summary(change):
    item = _api_item()
    item.update(change)
    assert workbench_ui._inventory_threshold_summary(item, verified=True) is None


@pytest.mark.parametrize("sku", ["A100", "B200", "C300"])
def test_contract_skus_are_accepted(sku):
    summary = workbench_ui._inventory_threshold_summary(_api_item(sku), verified=True)
    assert summary is not None
    assert summary["SKU"] == sku


@pytest.mark.parametrize("item", [None, [], "api", 1, {"source_type": "api", "data": object()}])
def test_inventory_summary_degrades_safely_on_malformed_items(item):
    assert workbench_ui._inventory_threshold_summary(item, verified=True) is None


def test_non_inventory_api_is_not_forced_into_inventory_conclusion():
    non_inventory = {
        "source_type": "api",
        "evidence_id": "ev-orders",
        "snapshot": SNAPSHOT,
        "endpoint": "/orders/2026-06-01",
        "data": {"order_count": 3, "units": 6},
    }
    assert workbench_ui._inventory_threshold_summary(non_inventory, verified=True) is None
    assert workbench_ui._suspected_inventory_api(non_inventory) is False

    for item in (
        _api_item(snapshot="other-snapshot"),
        _api_item(sku="Z999"),
        _api_item(endpoint="https://evil.example/inventory/C300"),
        {"source_type": "api", "evidence_id": "ev-empty", "snapshot": SNAPSHOT, "data": {}},
    ):
        assert workbench_ui._suspected_inventory_api(item) is True


def test_inventory_summary_requires_unique_038_binding():
    item = _api_item()
    valid_sections = [_section("库存快照", "ev-stock")]
    valid_audit = [_audit()]
    valid_links = workbench_ui.evidence_links(valid_audit, [item], valid_sections)["calls"]
    assert valid_links[0]["matched"] is True
    assert workbench_ui._inventory_threshold_summary(
        item, verified=valid_links[0]["matched"]
    ) is not None

    cases = [
        ("duplicate_evidence", [_audit()], [item, dict(item)], valid_sections),
        (
            "ambiguous_calls",
            [_audit(), _audit()],
            [item],
            valid_sections,
        ),
        ("wrong_tool", [_audit("sales_summary")], [item], valid_sections),
        ("failed_call", [_audit(status="failed")], [item], valid_sections),
        (
            "ambiguous_sections",
            [_audit()],
            [item],
            [_section("库存快照", "ev-stock"), _section("库存快照副本", "ev-stock")],
        ),
    ]
    for name, audit, evidence, sections in cases:
        links = workbench_ui.evidence_links(audit, evidence, sections)["calls"]
        assert not any(link["matched"] for link in links), name
        assert workbench_ui._inventory_threshold_summary(
            evidence[0], verified=any(link["matched"] for link in links)
        ) is None, name

    assert workbench_ui._inventory_threshold_summary(item, verified=False) is None


def test_apptest_c300_sales_threshold_and_disclaimers(monkeypatch):
    sales = _sales_item()
    stock = _api_item("C300", on_hand=11, reserved=1, safety_stock=9, evidence_id="ev-c300")
    report = _report(
        task_id="run-c300",
        sections=[
            _section("销售汇总", "ev-sales", "2026-06-02 华南：1 笔订单，共 6 件，销售额 ¥480.00。"),
            _section("库存快照", "ev-c300", "C300 在库 11 件，预留 1 件，可用 10 件，安全库存 9 件。"),
        ],
        evidence=[sales, stock],
        audit=[
            _audit("sales_summary", evidence_id="ev-sales"),
            _audit(evidence_id="ev-c300"),
        ],
    )
    fake = FakeWorkbenchAPI(
        threads_enabled=True,
        runs={"thread-demo": [{"run_id": "run-c300", "task": {"kind": "overview"}, "report": report}]},
    )
    app = _open_app(monkeypatch, fake)
    app.text_input[0].input(ANALYST_TOKEN).run()

    assert not app.exception
    assert not app.error
    assert _threshold_payload(app, "C300") == {
        "SKU": "C300",
        "固定快照": SNAPSHOT,
        "可用量": 10,
        "安全库存": 9,
        DIFFERENCE_KEY: 1,
        "阈值对比": "高于",
    }
    business_payloads = [
        item.get("业务数据") for item in _all_json_objects(app)
        if isinstance(item.get("业务数据"), dict)
    ]
    assert any(
        payload.get("订单数") == 1
        and payload.get("销售件数") == 6
        and payload.get("销售额（元）") == "¥480.00"
        for payload in business_payloads
    )
    rendered = _visible_text(app)
    assert "销售按日及地区汇总，库存按商品独立查询" in rendered
    assert "不预测缺货、不生成采购量、不发起业务操作" in rendered
    assert "低于阈值不等于账实不符，也不触发 24 小时差异登记制度" in rendered


def test_apptest_history_switch_and_failure_do_not_reuse_inventory_values(monkeypatch):
    c300 = _api_item("C300", on_hand=11, reserved=1, safety_stock=9, evidence_id="ev-c300")
    b200 = _api_item("B200", on_hand=7, reserved=2, safety_stock=8, evidence_id="ev-b200")
    invalid = _api_item(
        "A100",
        evidence_id="ev-a100",
        data={"sku": "A100", "snapshot": SNAPSHOT, "on_hand": 8, "safety_stock": 10},
    )
    reports = {
        "run-c300": _report(
            task_id="run-c300",
            sections=[_section("库存快照", "ev-c300")],
            evidence=[c300],
            audit=[_audit(evidence_id="ev-c300")],
        ),
        "run-b200": _report(
            task_id="run-b200",
            sections=[_section("库存快照", "ev-b200")],
            evidence=[b200],
            audit=[_audit(evidence_id="ev-b200")],
        ),
        "run-invalid": _report(
            task_id="run-invalid",
            sections=[_section("库存快照", "ev-a100")],
            evidence=[invalid],
            audit=[_audit(evidence_id="ev-a100")],
        ),
        "run-failed": _report(
            task_id="run-failed",
            status="partial",
            stop_reason="missing_evidence",
            sections=[],
            evidence=[],
            audit=[_audit(evidence_id="ev-missing", status="failed")],
            missing_tools=["inventory_status"],
        ),
    }
    runs = [
        {"run_id": run_id, "task": {"kind": "inventory"}, "report": report}
        for run_id, report in reports.items()
    ]
    fake = FakeWorkbenchAPI(threads_enabled=True, runs={"thread-demo": runs})
    app = _open_app(monkeypatch, fake)
    app.text_input[0].input(ANALYST_TOKEN).run()
    assert not app.exception
    assert not app.error
    assert _threshold_payload(app, "C300")["阈值对比"] == "高于"
    assert _threshold_payload(app, "C300")[DIFFERENCE_KEY] == 1
    assert _threshold_payload(app, "B200") is None

    _select_history(app, "run-b200")
    assert not app.exception
    assert not app.error
    assert _threshold_payload(app, "B200")["阈值对比"] == "低于"
    assert _threshold_payload(app, "B200")[DIFFERENCE_KEY] == -3
    assert _threshold_payload(app, "C300") is None
    assert "C300" not in _visible_text(app)

    _select_history(app, "run-invalid")
    assert not app.exception
    assert not app.error
    assert _threshold_payload(app, "A100") is None
    assert _threshold_payload(app, "C300") is None
    assert _threshold_payload(app, "B200") is None
    invalid_text = _visible_text(app)
    assert "安全库存对比：未形成肯定结论" in invalid_text
    assert "高于安全库存" not in invalid_text
    assert "低于安全库存" not in invalid_text
    assert "等于安全库存" not in invalid_text
    assert "C300" not in invalid_text
    assert "B200" not in invalid_text

    _select_history(app, "run-failed")
    assert not app.exception
    assert not app.error
    failed_text = _visible_text(app)
    assert "安全库存对比" not in failed_text
    assert "C300" not in failed_text
    assert "B200" not in failed_text
    assert "A100" not in failed_text
    assert "结果摘要：库存服务超时，未取得有效结果" in failed_text


def test_apptest_non_inventory_api_omits_inventory_hint(monkeypatch):
    orders = {
        "source_type": "api",
        "evidence_id": "ev-orders",
        "snapshot": SNAPSHOT,
        "endpoint": "/orders/2026-06-01",
        "data": {"order_count": 3, "units": 6},
    }
    report = _report(
        task_id="run-orders",
        sections=[_section("订单查询", "ev-orders", "订单 3 笔。")],
        evidence=[orders],
        audit=[_audit(evidence_id="ev-orders")],
    )
    fake = FakeWorkbenchAPI(
        threads_enabled=True,
        runs={"thread-demo": [{"run_id": "run-orders", "task": {"kind": "overview"}, "report": report}]},
    )
    app = _open_app(monkeypatch, fake)
    app.text_input[0].input(ANALYST_TOKEN).run()

    assert not app.exception
    assert not app.error
    assert "/orders/2026-06-01" in _visible_text(app)
    assert "安全库存对比" not in _visible_text(app)
    assert not [
        item for item in _all_json_objects(app)
        if "安全库存对比" in (item.get("业务数据") or {})
    ]


def test_apptest_counterexamples_show_no_affirmative_difference_in_section_and_call(monkeypatch):
    items = [
        _api_item("C300", evidence_id="ev-snap", snapshot="other-snapshot"),
        _api_item("Z999", evidence_id="ev-z999"),
        _api_item("C300", evidence_id="ev-url", endpoint="https://evil.example/inventory/C300"),
    ]
    report = _report(
        task_id="run-counterexamples",
        sections=[
            _section("快照不一致", "ev-snap"),
            _section("非契约 SKU", "ev-z999"),
            _section("外站接口", "ev-url"),
        ],
        evidence=items,
        audit=[
            _audit(evidence_id="ev-snap"),
            _audit(evidence_id="ev-z999"),
            _audit(evidence_id="ev-url"),
        ],
    )
    fake = FakeWorkbenchAPI(
        threads_enabled=True,
        runs={"thread-demo": [{"run_id": "run-counterexamples", "task": {"kind": "inventory"}, "report": report}]},
    )
    app = _open_app(monkeypatch, fake)
    app.text_input[0].input(ANALYST_TOKEN).run()

    assert not app.exception
    assert not app.error
    assert _threshold_payload(app, "C300") is None
    assert _threshold_payload(app, "Z999") is None
    assert not [
        item for item in _all_json_objects(app)
        if "安全库存对比" in (item.get("业务数据") or {})
    ]

    affirmative = ("高于安全库存", "低于安全库存", "等于安全库存")
    section_blocks = _section_blocks(app)
    assert len(section_blocks) == 3
    for block in section_blocks:
        text = _block_text(block)
        assert "安全库存对比：未形成肯定结论" in text
        assert not any(phrase in text for phrase in affirmative)

    for index in range(3):
        _select_call(app, index)
        assert not app.exception
        assert not app.error
        call_text = _block_text(_call_entry_block(app))
        assert "对应依据：库存 HTTP API" in call_text
        assert "安全库存对比：未形成肯定结论" in call_text
        assert not any(phrase in call_text for phrase in affirmative)
