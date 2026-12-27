"""EA-051: content digest consistency checks for derived workbench conclusions."""

from __future__ import annotations

import copy
import json

import pytest

from enterprise_rag.apps.enterprise_agent import ui as workbench_ui
from enterprise_rag.apps.enterprise_agent.contracts import (
    InventoryData,
    SNAPSHOT,
    SalesData,
)
from enterprise_rag.apps.enterprise_agent.tools import content_digest

from test_workbench_evidence import (
    ANALYST_TOKEN,
    VIEWER_TOKEN,
    FakeWorkbenchAPI,
    _expander_text,
    _json_objects,
    _open_app,
    _rendered_text,
    _report,
    _select_call,
)


def _inventory_item(
    sku: str = "C300",
    *,
    on_hand: int = 11,
    reserved: int = 1,
    safety_stock: int = 9,
    evidence_id: str = "ev-stock",
) -> dict:
    data = InventoryData(
        sku=sku,
        snapshot=SNAPSHOT,
        on_hand=on_hand,
        reserved=reserved,
        safety_stock=safety_stock,
    )
    item = {
        "source_type": "api",
        "evidence_id": evidence_id,
        "snapshot": SNAPSHOT,
        "endpoint": f"/inventory/{sku}",
        "data": data.model_dump(mode="json"),
        "content_hash": content_digest(data),
    }
    return item


def _sales_item(
    *,
    evidence_id: str = "ev-sales",
    day: str = "2026-06-01",
    region: str = "华东",
    order_count: int = 2,
    units: int = 12,
    revenue_cents: int = 145000,
) -> dict:
    values = SalesData(
        order_count=order_count,
        units=units,
        revenue_cents=revenue_cents,
    )
    return {
        "source_type": "sql",
        "evidence_id": evidence_id,
        "snapshot": SNAPSHOT,
        "query_id": "daily_sales_v1",
        "parameters": {"day": day, "region": region},
        "data": values.model_dump(mode="json"),
        "content_hash": content_digest(values),
    }


def _audit(tool: str, evidence_id: str) -> dict:
    return {
        "call_id": f"call-{tool}-{evidence_id}",
        "tool": tool,
        "status": "ok",
        "code": "ok",
        "elapsed_ms": 1.0,
        "evidence_id": evidence_id,
    }


def _sales_run(
    run_id: str,
    *,
    day: str,
    region: str,
    order_count: int,
    units: int,
    revenue_cents: int,
) -> dict:
    evidence_id = f"ev-{run_id}"
    report = _report(
        task_id=run_id,
        sections=[{
            "title": "销售汇总",
            "text": f"{day} {region} 合成销售章节",
            "evidence_id": evidence_id,
        }],
        evidence=[_sales_item(
            evidence_id=evidence_id,
            day=day,
            region=region,
            order_count=order_count,
            units=units,
            revenue_cents=revenue_cents,
        )],
        audit=[_audit("sales_summary", evidence_id)],
        missing_tools=[],
    )
    return {
        "run_id": run_id,
        "task": {
            "kind": "overview",
            "day": day,
            "region": region,
            "question": "合成销售问题",
        },
        "report": report,
    }


def _sales_pair() -> tuple[dict, dict]:
    return (
        _sales_run(
            "run-east-0601",
            day="2026-06-01",
            region="华东",
            order_count=2,
            units=12,
            revenue_cents=145000,
        ),
        _sales_run(
            "run-east-0602",
            day="2026-06-02",
            region="华东",
            order_count=1,
            units=4,
            revenue_cents=60000,
        ),
    )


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


def _open_analyst(monkeypatch, fake: FakeWorkbenchAPI):
    app = _open_app(monkeypatch, fake)
    app.text_input[0].input(ANALYST_TOKEN).run()
    assert not app.exception
    assert not app.error
    return app


def _select_history(app, run_id: str) -> None:
    next(box for box in app.selectbox if box.label == "会话记录").select(run_id).run()


def _select_comparison(app, run_id: str) -> None:
    next(
        box for box in app.selectbox if box.label == "选择另一条历史记录"
    ).select(run_id).run()


def _comparison_box(app):
    return next(box for box in app.selectbox if box.label == "选择另一条历史记录")


def _mutate_inventory_digest(item: dict, case: str) -> None:
    if case == "missing":
        item.pop("content_hash")
    elif case == "none":
        item["content_hash"] = None
    elif case == "non_string":
        item["content_hash"] = 7
    elif case == "empty":
        item["content_hash"] = ""
    elif case == "short":
        item["content_hash"] = "a" * 63
    elif case == "uppercase":
        item["content_hash"] = "A" * 64
    elif case == "non_hex":
        item["content_hash"] = "g" * 64
    elif case == "whitespace":
        item["content_hash"] = f" {item['content_hash']} "
    elif case == "stale":
        item["data"]["on_hand"] = 12
    elif case == "invalid_contract":
        item["data"]["reserved"] = -1
    elif case == "snapshot":
        item["snapshot"] = "other-snapshot"
    elif case == "endpoint":
        item["endpoint"] = "/inventory/B200"
    else:
        raise AssertionError(f"unknown inventory digest case {case}")


def _mutate_sales_digest(pair: tuple[dict, dict], case: str) -> tuple[dict, dict]:
    current, other = copy.deepcopy(pair)
    current_item = current["report"]["evidence"][0]
    other_item = other["report"]["evidence"][0]
    if case == "current_missing":
        current_item.pop("content_hash")
    elif case == "other_none":
        other_item["content_hash"] = None
    elif case == "current_non_string":
        current_item["content_hash"] = 7
    elif case == "other_short":
        other_item["content_hash"] = "a" * 63
    elif case == "current_uppercase":
        current_item["content_hash"] = "A" * 64
    elif case == "other_non_hex":
        other_item["content_hash"] = "g" * 64
    elif case == "current_stale":
        current_item["data"]["revenue_cents"] += 100
    elif case == "other_stale":
        other_item["data"]["units"] += 1
    elif case == "swapped":
        current_item["content_hash"], other_item["content_hash"] = (
            other_item["content_hash"],
            current_item["content_hash"],
        )
    else:
        raise AssertionError(f"unknown sales digest case {case}")
    return current, other


def test_tool_content_digest_matches_ui_positive_fixtures():
    inventory = _inventory_item()
    sales = _sales_item()

    inventory_data = InventoryData.model_validate(inventory["data"])
    sales_data = SalesData.model_validate(sales["data"])
    assert inventory["content_hash"] == content_digest(inventory_data)
    assert sales["content_hash"] == content_digest(sales_data)
    assert workbench_ui._content_hash_error(inventory, inventory_data) is None
    assert workbench_ui._content_hash_error(sales, sales_data) is None


@pytest.mark.parametrize(
    ("case", "expected"),
    [
        ("missing", "证据摘要缺失"),
        ("none", "证据摘要缺失"),
        ("non_string", "证据摘要格式无效"),
        ("empty", "证据摘要格式无效"),
        ("short", "证据摘要格式无效"),
        ("uppercase", "证据摘要格式无效"),
        ("non_hex", "证据摘要格式无效"),
        ("whitespace", "证据摘要格式无效"),
        ("stale", "证据摘要与数据不一致"),
        ("invalid_contract", "库存数据不符合严格契约"),
        ("snapshot", "固定快照不一致或缺失"),
        ("endpoint", "库存接口不匹配"),
    ],
)
def test_inventory_digest_checks_preserve_specific_failure_reasons(case, expected):
    item = _inventory_item()
    _mutate_inventory_digest(item, case)

    summary, reason = workbench_ui._inventory_threshold_result(item, verified=True)

    assert summary is None
    assert reason == expected


def test_inventory_apptest_checks_both_entry_points_and_keeps_independent_item(monkeypatch):
    valid = _inventory_item("C300", on_hand=11, reserved=1, safety_stock=9, evidence_id="ev-valid")
    stale = _inventory_item("B200", on_hand=7, reserved=2, safety_stock=8, evidence_id="ev-stale")
    stale["data"]["on_hand"] = 8
    missing = _inventory_item("A100", on_hand=12, reserved=2, safety_stock=10, evidence_id="ev-missing")
    missing.pop("content_hash")
    items = [valid, stale, missing]
    report = _report(
        task_id="run-inventory-digest",
        sections=[
            {"title": "有效库存", "text": "有效库存章节", "evidence_id": "ev-valid"},
            {"title": "摘要错配", "text": "摘要错配章节", "evidence_id": "ev-stale"},
            {"title": "摘要缺失", "text": "摘要缺失章节", "evidence_id": "ev-missing"},
        ],
        evidence=items,
        audit=[
            _audit("inventory_status", "ev-valid"),
            _audit("inventory_status", "ev-stale"),
            _audit("inventory_status", "ev-missing"),
        ],
        missing_tools=[],
    )
    fake = FakeWorkbenchAPI(
        threads_enabled=True,
        runs={"thread-demo": [{"run_id": "run-inventory-digest", "task": {"kind": "inventory"}, "report": report}]},
    )
    app = _open_analyst(monkeypatch, fake)

    rendered = _visible_text(app)
    assert _threshold_payload(app, "C300")["阈值对比"] == "高于"
    assert _threshold_payload(app, "B200") is None
    assert _threshold_payload(app, "A100") is None
    assert "有效库存章节" in rendered
    assert "摘要错配章节" in rendered
    assert "摘要缺失章节" in rendered
    assert "证据摘要与数据不一致" in rendered
    assert "证据摘要缺失" in rendered
    assert workbench_ui.CONTENT_HASH_DISCLAIMER in rendered
    for digest in (valid["content_hash"], stale["content_hash"]):
        assert digest not in rendered

    affirmative = ("高于安全库存", "低于安全库存", "等于安全库存")
    section_blocks = _section_blocks(app)
    assert len(section_blocks) == 3
    assert "高于安全库存" in _block_text(section_blocks[0])
    for block in section_blocks[1:]:
        text = _block_text(block)
        assert "安全库存对比：未形成肯定结论" in text
        assert not any(phrase in text for phrase in affirmative)

    for index, expected in enumerate(("高于安全库存", "证据摘要与数据不一致", "证据摘要缺失")):
        _select_call(app, index)
        assert not app.exception
        assert not app.error
        call_text = _block_text(_call_entry_block(app))
        assert expected in call_text
        if index:
            assert not any(phrase in call_text for phrase in affirmative)

    _select_call(app, 0)
    next(button for button in app.button if button.label == "定位对应章节").click().run()
    assert not app.exception
    assert not app.error
    assert "▶ 当前定位章节" in _visible_text(app)
    assert _threshold_payload(app, "C300")["阈值对比"] == "高于"


@pytest.mark.parametrize(
    ("case", "expected"),
    [
        ("current_missing", "当前记录：证据摘要缺失"),
        ("other_none", "另一条记录：证据摘要缺失"),
        ("current_non_string", "当前记录：证据摘要格式无效"),
        ("other_short", "另一条记录：证据摘要格式无效"),
        ("current_uppercase", "当前记录：证据摘要格式无效"),
        ("other_non_hex", "另一条记录：证据摘要格式无效"),
        ("current_stale", "当前记录：证据摘要与数据不一致"),
        ("other_stale", "另一条记录：证据摘要与数据不一致"),
        ("swapped", "当前记录：证据摘要与数据不一致"),
    ],
)
def test_sales_comparison_requires_matching_digest_on_both_sides(case, expected):
    current, other = _mutate_sales_digest(_sales_pair(), case)

    result = workbench_ui._sales_comparison(current, other)

    assert result["status"] == "unavailable"
    assert expected in result["reason"]
    assert "difference" not in result


def test_sales_digest_does_not_cover_parameters_or_replace_original_contracts():
    current, other = _sales_pair()
    other["report"]["evidence"][0]["parameters"]["day"] = "2026-06-01"

    parameter_result = workbench_ui._sales_comparison(current, other)

    assert parameter_result["status"] == "unavailable"
    assert "任务日期或地区与销售证据不一致" in parameter_result["reason"]
    assert "证据摘要" not in parameter_result["reason"]

    current, other = _sales_pair()
    other["report"]["evidence"][0]["query_id"] = "daily_sales_v2"
    query_result = workbench_ui._sales_comparison(current, other)
    assert query_result["status"] == "unavailable"
    assert "daily_sales_v1" in query_result["reason"]


@pytest.mark.parametrize(
    ("case", "expected"),
    [
        ("current_missing", "证据摘要缺失"),
        ("other_none", "证据摘要缺失"),
        ("current_non_string", "证据摘要格式无效"),
        ("other_short", "证据摘要格式无效"),
        ("current_uppercase", "证据摘要格式无效"),
        ("other_non_hex", "证据摘要格式无效"),
        ("current_stale", "证据摘要与数据不一致"),
        ("other_stale", "证据摘要与数据不一致"),
        ("swapped", "证据摘要与数据不一致"),
    ],
)
def test_apptest_sales_digest_failures_show_reason_without_hash_or_difference(monkeypatch, case, expected):
    current, other = _mutate_sales_digest(_sales_pair(), case)
    fake = FakeWorkbenchAPI(threads_enabled=True, runs={"thread-demo": [current, other]})
    app = _open_analyst(monkeypatch, fake)

    _select_comparison(app, other["run_id"])

    assert not app.exception
    assert not app.error
    rendered = _rendered_text(app)
    assert "销售报告比较：不出差额" in rendered
    assert expected in rendered
    assert "差额（后日−前日）" not in rendered
    assert workbench_ui.CONTENT_HASH_DISCLAIMER in rendered
    for run in (current, other):
        digest = run["report"]["evidence"][0].get("content_hash")
        if isinstance(digest, str) and digest:
            assert digest not in rendered


def test_apptest_data_change_clears_selection_and_requires_new_digest_then_reselect(monkeypatch):
    current, other = _sales_pair()
    fake = FakeWorkbenchAPI(threads_enabled=True, runs={"thread-demo": [current, other]})
    app = _open_analyst(monkeypatch, fake)
    _select_comparison(app, other["run_id"])
    assert "金额 -¥850.00" in _rendered_text(app)

    current["report"]["evidence"][0]["data"]["revenue_cents"] = 145100
    app.run()
    assert not app.exception
    assert not app.error
    assert "差额（后日−前日）" not in _rendered_text(app)
    assert _comparison_box(app).value is None

    _select_comparison(app, other["run_id"])
    assert not app.exception
    assert not app.error
    assert "证据摘要与数据不一致" in _rendered_text(app)
    assert "差额（后日−前日）" not in _rendered_text(app)

    current["report"]["evidence"][0]["content_hash"] = content_digest(
        SalesData.model_validate(current["report"]["evidence"][0]["data"])
    )
    app.run()
    assert not app.exception
    assert not app.error
    assert "差额（后日−前日）" not in _rendered_text(app)
    assert _comparison_box(app).value is None

    _select_comparison(app, other["run_id"])
    rendered = _rendered_text(app)
    assert "金额 -¥851.00" in rendered
    assert workbench_ui.CONTENT_HASH_DISCLAIMER in rendered
    assert current["report"]["evidence"][0]["content_hash"] not in rendered


def test_valid_sales_digest_comparison_keeps_viewer_boundary(monkeypatch):
    current, other = _sales_pair()
    fake = FakeWorkbenchAPI(threads_enabled=True, runs={"thread-demo": [current, other]})
    app = _open_analyst(monkeypatch, fake)
    _select_comparison(app, other["run_id"])
    assert "差额（后日−前日）" in _rendered_text(app)

    app.text_input[0].input(VIEWER_TOKEN).run()
    assert not app.exception
    assert not app.error
    rendered = _rendered_text(app)
    assert "销售报告只读比较" not in rendered
    assert not [box for box in app.selectbox if box.label == "选择另一条历史记录"]
