"""EA-094F: static inventory form scope notice next to the product control."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
import httpx
import pytest

from enterprise_rag.apps.enterprise_agent.contracts import InventoryData
from enterprise_rag.apps.enterprise_agent.tools import content_digest

from test_workbench_api import (
    ANALYST_TOKEN as WORKBENCH_ANALYST_TOKEN,
    VIEWER_TOKEN as WORKBENCH_VIEWER_TOKEN,
    _FakeRedisFactory,
    _all_text,
    _click,
    _select,
    _set_question,
)
from test_workbench_overview_scope import (
    OverviewScopeHarness,
    _open_analyst_harness,
    _runs,
)
from test_workbench_scenarios import (
    ANALYST_TOKEN as SCENARIO_ANALYST_TOKEN,
    VIEWER_TOKEN as SCENARIO_VIEWER_TOKEN,
    ScenarioAPI,
    _open_app,
    _submit_report,
)

ROOT = Path(__file__).resolve().parents[2]
DEMO = ROOT / "docs/enterprise_agent_demo.md"
SNAPSHOT = "qh-2026-06-v1"
C300_STOCK = {
    "sku": "C300",
    "snapshot": SNAPSHOT,
    "on_hand": 11,
    "reserved": 1,
    "safety_stock": 9,
}

OVERVIEW_FORM_SCOPE_NOTICE = (
    "口径说明：销售日期与区域只筛选销售汇总，不影响库存；"
    "库存仅按商品查询固定快照，非实时数据，且无仓区维度。"
)
INVENTORY_FORM_SCOPE_NOTICE = (
    "口径说明：库存仅按商品查询固定快照，非实时数据，且无仓区维度。"
)


def _scope_captions(app) -> list[str]:
    return [
        caption.value for caption in app.caption
        if isinstance(caption.value, str) and caption.value.startswith("口径说明：")
    ]


def _select_labels(app) -> set[str]:
    return {box.label for box in app.selectbox}


def _assert_no_writes(fake: ScenarioAPI) -> None:
    assert fake.put_payloads == []
    assert not any(method != "GET" for method, _path in fake.requests)


def _assert_notice_wording(notice: str) -> None:
    assert not any(character.isdigit() for character in notice)
    for phrase in ("成功", "已取得", "已确认", "可用", "在库", "安全库存", "已获取", "保证", "预计"):
        assert phrase not in notice


def _calls_by_name(calls: list[tuple[str, dict]]) -> dict[str, list[dict]]:
    grouped: dict[str, list[dict]] = {}
    for name, params in calls:
        grouped.setdefault(name, []).append(params)
    return grouped


def _evidence_for(report: dict, source_type: str) -> dict:
    items = [item for item in report["evidence"] if item["source_type"] == source_type]
    assert len(items) == 1
    return items[0]


def test_apptest_form_scope_notice_modes_policy_viewer_switch_without_residue_or_submit(monkeypatch):
    fake = ScenarioAPI()
    app = _open_app(monkeypatch, fake)
    app.text_input[0].input(SCENARIO_ANALYST_TOKEN).run()
    assert not app.exception and not app.error

    assert _scope_captions(app) == [OVERVIEW_FORM_SCOPE_NOTICE]
    _assert_notice_wording(_scope_captions(app)[0])
    assert {"销售日期", "区域", "商品"} <= _select_labels(app)

    _select(app, "任务类型", "inventory")
    assert not app.exception and not app.error
    assert _scope_captions(app) == [INVENTORY_FORM_SCOPE_NOTICE]
    _assert_notice_wording(_scope_captions(app)[0])
    assert "商品" in _select_labels(app)
    assert "销售日期" not in _select_labels(app)
    assert "区域" not in _select_labels(app)
    assert "销售日期与区域只筛选销售汇总" not in _all_text(app)

    _select(app, "任务类型", "sales")
    assert not app.exception and not app.error
    assert _scope_captions(app) == []
    assert "口径说明" not in _all_text(app)
    assert "商品" not in _select_labels(app)
    assert {"销售日期", "区域"} <= _select_labels(app)

    _select(app, "任务类型", "policy")
    assert not app.exception and not app.error
    assert _scope_captions(app) == []
    assert "口径说明" not in _all_text(app)
    assert "商品" not in _select_labels(app)
    assert "销售日期" not in _select_labels(app)
    assert "区域" not in _select_labels(app)

    _select(app, "任务类型", "inventory")
    _select(app, "任务类型", "overview")
    assert not app.exception and not app.error
    assert _scope_captions(app) == [OVERVIEW_FORM_SCOPE_NOTICE]
    assert {"销售日期", "区域", "商品"} <= _select_labels(app)
    _assert_no_writes(fake)

    switch_start = len(fake.requests)
    app.text_input[0].input(SCENARIO_VIEWER_TOKEN).run()
    assert not app.exception and not app.error
    viewer_text = _all_text(app)
    assert "制度查阅" in viewer_text
    assert next(box for box in app.selectbox if box.label == "任务类型").options == ["仓库制度"]
    assert "商品" not in _select_labels(app)
    assert "销售日期" not in _select_labels(app)
    assert "区域" not in _select_labels(app)
    assert _scope_captions(app) == []
    assert "口径说明" not in viewer_text
    assert fake.put_payloads == []
    assert not any(method != "GET" for method, _path in fake.requests[switch_start:])

    app.text_input[0].input(SCENARIO_ANALYST_TOKEN).run()
    assert not app.exception and not app.error
    assert "分析员" in _all_text(app)
    assert {"业务概览", "销售汇总", "库存快照", "仓库制度"} <= set(
        next(box for box in app.selectbox if box.label == "任务类型").options
    )
    _select(app, "任务类型", "overview")
    assert not app.exception and not app.error
    assert _scope_captions(app) == [OVERVIEW_FORM_SCOPE_NOTICE]
    assert {"销售日期", "区域", "商品"} <= _select_labels(app)
    _assert_no_writes(fake)


def test_apptest_same_sku_date_region_change_keeps_inventory_parameter(monkeypatch):
    fake = ScenarioAPI()
    app = _open_app(monkeypatch, fake)
    app.text_input[0].input(SCENARIO_ANALYST_TOKEN).run()
    assert not app.exception and not app.error

    _select(app, "任务类型", "overview")
    _select(app, "商品", "C300")
    _select(app, "销售日期", "2026-06-01")
    _select(app, "区域", "华东")
    _submit_report(app, "口径演练：核对 2026-06-01 华东销售与 C300 库存。")
    assert not app.exception and not app.error
    assert len(fake.put_payloads) == 1
    first = fake.put_payloads[0]["payload"]
    assert first["kind"] == "overview"
    assert first["sku"] == "C300"
    assert first["day"] == "2026-06-01"
    assert first["region"] == "华东"

    _select(app, "销售日期", "2026-06-02")
    _select(app, "区域", "华南")
    assert next(box for box in app.selectbox if box.label == "商品").value == "C300"
    _submit_report(app, "口径演练：核对 2026-06-02 华南销售与 C300 库存。")
    assert not app.exception and not app.error
    assert len(fake.put_payloads) == 2
    second = fake.put_payloads[1]["payload"]
    assert second["kind"] == "overview"
    assert second["sku"] == first["sku"] == "C300"
    assert second["day"] == "2026-06-02"
    assert second["region"] == "华南"
    assert set(second) == set(first)
    assert {
        key: value for key, value in first.items()
        if key not in {"day", "region", "question"}
    } == {
        key: value for key, value in second.items()
        if key not in {"day", "region", "question"}
    }

    _select(app, "任务类型", "inventory")
    assert _scope_captions(app) == [INVENTORY_FORM_SCOPE_NOTICE]
    _select(app, "商品", "C300")
    _submit_report(app, "口径演练：查询 C300 固定库存快照。")
    assert not app.exception and not app.error
    assert len(fake.put_payloads) == 3
    inventory = fake.put_payloads[2]["payload"]
    assert inventory["kind"] == "inventory"
    assert inventory["sku"] == first["sku"] == "C300"
    assert "day" not in inventory and "region" not in inventory


def test_form_scope_notice_wording_and_demo_doc():
    for notice in (OVERVIEW_FORM_SCOPE_NOTICE, INVENTORY_FORM_SCOPE_NOTICE):
        _assert_notice_wording(notice)

    demo = DEMO.read_text(encoding="utf-8")
    assert OVERVIEW_FORM_SCOPE_NOTICE in demo
    assert INVENTORY_FORM_SCOPE_NOTICE in demo
    assert "不预告取数成功，也不展示库存数值" in demo
    assert "切换任务类型时旧说明不残留，也不触发额外提交" in demo
    assert "同 SKU 更换销售日期或区域时，商品参数保持不变" in demo


@pytest.fixture
def scope_harness(monkeypatch):
    pytest.importorskip("langgraph.graph")
    import enterprise_rag.api.main as main_module

    monkeypatch.setattr(main_module, "Redis", _FakeRedisFactory)
    harness = OverviewScopeHarness(monkeypatch)
    app = harness.build_app()
    with TestClient(app) as client:
        harness.client = client
        original = httpx.Client.request
        monkeypatch.setattr(httpx.Client, "request", harness.redirect(original))
        try:
            yield harness
        finally:
            harness.memory_store.close()


def test_apptest_overview_harness_same_c300_changes_date_region_only(scope_harness):
    harness = scope_harness
    app = _open_analyst_harness(harness)
    thread_id = next(box for box in app.selectbox if box.label == "当前会话").value

    assert _scope_captions(app) == [OVERVIEW_FORM_SCOPE_NOTICE]
    calls_start = len(harness.tools.calls)
    _select(app, "销售日期", "2026-06-01")
    _select(app, "区域", "华东")
    _select(app, "商品", "C300")
    _set_question(app, "口径演练：核对 2026-06-01 华东销售与 C300 库存。")
    _click(app, "生成报告")
    assert not app.exception and not app.error
    first_run = harness.requests("PUT")[-1]["path"].split("/")[5]
    first_calls = _calls_by_name(harness.tools.calls[calls_start:])
    first_runs = _runs(harness, thread_id)
    first_task = first_runs[first_run]["task"]
    assert first_task == {
        "kind": "overview",
        "question": "口径演练：核对 2026-06-01 华东销售与 C300 库存。",
        "day": "2026-06-01",
        "region": "华东",
        "sku": "C300",
    }
    assert first_calls["sales_summary"] == [{"day": "2026-06-01", "region": "华东"}]
    assert first_calls["inventory_status"] == [{"sku": "C300"}]
    first_report = first_runs[first_run]["report"]
    first_sql = _evidence_for(first_report, "sql")
    first_api = _evidence_for(first_report, "api")
    assert first_sql["snapshot"] == SNAPSHOT
    assert first_sql["parameters"] == {"day": "2026-06-01", "region": "华东"}
    assert first_api["snapshot"] == SNAPSHOT
    assert first_api["endpoint"] == "/inventory/C300"
    assert first_api["data"] == C300_STOCK
    assert first_api["content_hash"] == content_digest(
        InventoryData.model_validate(first_api["data"])
    )
    assert _scope_captions(app) == [OVERVIEW_FORM_SCOPE_NOTICE]

    _select(app, "销售日期", "2026-06-02")
    _select(app, "区域", "华南")
    assert next(box for box in app.selectbox if box.label == "商品").value == "C300"
    calls_start = len(harness.tools.calls)
    _set_question(app, "口径演练：核对 2026-06-02 华南销售与 C300 库存。")
    _click(app, "生成报告")
    assert not app.exception and not app.error
    second_run = harness.requests("PUT")[-1]["path"].split("/")[5]
    assert second_run != first_run
    second_calls = _calls_by_name(harness.tools.calls[calls_start:])
    second_runs = _runs(harness, thread_id)
    second_task = second_runs[second_run]["task"]
    assert second_task == {
        "kind": "overview",
        "question": "口径演练：核对 2026-06-02 华南销售与 C300 库存。",
        "day": "2026-06-02",
        "region": "华南",
        "sku": "C300",
    }
    assert second_task["day"] != first_task["day"]
    assert second_task["region"] != first_task["region"]
    assert second_task["sku"] == first_task["sku"] == "C300"
    assert second_calls["sales_summary"] == [{"day": "2026-06-02", "region": "华南"}]
    assert second_calls["inventory_status"] == [{"sku": "C300"}]
    assert second_calls["inventory_status"] == first_calls["inventory_status"]
    second_report = second_runs[second_run]["report"]
    second_sql = _evidence_for(second_report, "sql")
    second_api = _evidence_for(second_report, "api")
    assert second_sql["snapshot"] == SNAPSHOT
    assert second_sql["parameters"] == {"day": "2026-06-02", "region": "华南"}
    assert second_api["snapshot"] == first_api["snapshot"] == SNAPSHOT
    assert second_api["data"] == first_api["data"]
    assert second_api["endpoint"] == first_api["endpoint"] == "/inventory/C300"
    assert second_api["content_hash"] == first_api["content_hash"]
    assert second_api["evidence_id"] != first_api["evidence_id"]
    assert _scope_captions(app) == [OVERVIEW_FORM_SCOPE_NOTICE]

    calls_start = len(harness.tools.calls)
    _select(app, "任务类型", "inventory")
    assert not app.exception and not app.error
    assert _scope_captions(app) == [INVENTORY_FORM_SCOPE_NOTICE]
    _select(app, "商品", "C300")
    _set_question(app, "口径演练：查询 C300 固定库存快照。")
    _click(app, "生成报告")
    assert not app.exception and not app.error
    assert harness.requests("PUT")[-1]["json"] == {
        "kind": "inventory",
        "question": "口径演练：查询 C300 固定库存快照。",
        "sku": "C300",
    }
    third_run = harness.requests("PUT")[-1]["path"].split("/")[5]
    assert harness.tools.calls[calls_start:] == [("inventory_status", {"sku": "C300"})]
    third_runs = _runs(harness, thread_id)
    third_task = third_runs[third_run]["task"]
    assert third_task["kind"] == "inventory"
    assert third_task["sku"] == "C300"
    third_api = _evidence_for(third_runs[third_run]["report"], "api")
    assert third_api["snapshot"] == SNAPSHOT
    assert third_api["data"] == first_api["data"]
    assert third_api["endpoint"] == "/inventory/C300"

    puts_before = len(harness.requests("PUT"))
    _select(app, "任务类型", "sales")
    assert not app.exception and not app.error
    assert _scope_captions(app) == []
    assert "商品" not in _select_labels(app)
    assert {"销售日期", "区域"} <= _select_labels(app)
    _select(app, "任务类型", "policy")
    assert not app.exception and not app.error
    assert _scope_captions(app) == []
    assert "商品" not in _select_labels(app)
    assert "销售日期" not in _select_labels(app)
    assert "区域" not in _select_labels(app)
    assert "口径说明" not in _all_text(app)
    assert len(harness.requests("PUT")) == puts_before

    switch_start = len(harness.http_log)
    app.text_input[0].input(WORKBENCH_VIEWER_TOKEN).run()
    assert not app.exception and not app.error
    viewer_text = _all_text(app)
    assert "制度查阅" in viewer_text
    assert next(box for box in app.selectbox if box.label == "任务类型").options == ["仓库制度"]
    assert "商品" not in _select_labels(app)
    assert "销售日期" not in _select_labels(app)
    assert "区域" not in _select_labels(app)
    assert _scope_captions(app) == []
    assert "口径说明" not in viewer_text
    assert len(harness.requests("PUT")) == puts_before
    assert not any(entry["method"] != "GET" for entry in harness.http_log[switch_start:])

    app.text_input[0].input(WORKBENCH_ANALYST_TOKEN).run()
    assert not app.exception and not app.error
    assert "分析员" in _all_text(app)
    _select(app, "任务类型", "overview")
    assert not app.exception and not app.error
    assert _scope_captions(app) == [OVERVIEW_FORM_SCOPE_NOTICE]
    assert len(harness.requests("PUT")) == puts_before
    assert not harness.requests("POST", "/agent/tasks")
    assert not any(entry["path"].endswith("/resume") for entry in harness.http_log)
