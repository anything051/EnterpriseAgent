"""EA-094: static inventory form scope notice next to the product control."""

from __future__ import annotations

from pathlib import Path

from test_workbench_api import ANALYST_TOKEN, _all_text, _select
from test_workbench_scenarios import ScenarioAPI, _open_app, _submit_report

ROOT = Path(__file__).resolve().parents[2]
UI = ROOT / "src/enterprise_rag/apps/enterprise_agent/ui.py"
DEMO = ROOT / "docs/enterprise_agent_demo.md"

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


def test_apptest_form_scope_notice_both_modes_switching_without_residue_or_submit(monkeypatch):
    fake = ScenarioAPI()
    app = _open_app(monkeypatch, fake)
    app.text_input[0].input(ANALYST_TOKEN).run()
    assert not app.exception and not app.error

    assert _scope_captions(app) == [OVERVIEW_FORM_SCOPE_NOTICE]
    assert {"销售日期", "区域", "商品"} <= _select_labels(app)

    _select(app, "任务类型", "inventory")
    assert not app.exception and not app.error
    assert _scope_captions(app) == [INVENTORY_FORM_SCOPE_NOTICE]
    assert {"商品"} <= _select_labels(app)
    assert "销售日期" not in _select_labels(app)
    assert "区域" not in _select_labels(app)
    assert "销售日期与区域只筛选销售汇总" not in _all_text(app)

    _select(app, "任务类型", "overview")
    assert not app.exception and not app.error
    assert _scope_captions(app) == [OVERVIEW_FORM_SCOPE_NOTICE]
    assert {"销售日期", "区域", "商品"} <= _select_labels(app)
    assert "库存仅按商品查询固定快照，非实时数据，且无仓区维度。" in _all_text(app)

    _select(app, "任务类型", "sales")
    assert not app.exception and not app.error
    assert _scope_captions(app) == []
    assert "商品" not in _select_labels(app)

    _select(app, "任务类型", "inventory")
    _select(app, "任务类型", "overview")
    assert not app.exception and not app.error
    assert _scope_captions(app) == [OVERVIEW_FORM_SCOPE_NOTICE]

    _assert_no_writes(fake)


def test_apptest_same_sku_date_region_change_keeps_inventory_parameter(monkeypatch):
    fake = ScenarioAPI()
    app = _open_app(monkeypatch, fake)
    app.text_input[0].input(ANALYST_TOKEN).run()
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
    _select(app, "商品", "C300")
    _submit_report(app, "口径演练：查询 C300 固定库存快照。")
    assert not app.exception and not app.error
    assert len(fake.put_payloads) == 3
    inventory = fake.put_payloads[2]["payload"]
    assert inventory["kind"] == "inventory"
    assert inventory["sku"] == first["sku"] == "C300"
    assert "day" not in inventory and "region" not in inventory


def test_form_scope_notice_is_static_and_documented():
    for notice in (OVERVIEW_FORM_SCOPE_NOTICE, INVENTORY_FORM_SCOPE_NOTICE):
        assert not any(character.isdigit() for character in notice)
        for phrase in ("成功", "已取得", "已确认", "可用", "在库", "安全库存"):
            assert phrase not in notice

    ui = UI.read_text(encoding="utf-8")
    assert OVERVIEW_FORM_SCOPE_NOTICE in ui
    assert INVENTORY_FORM_SCOPE_NOTICE in ui
    assert (
        'payload["sku"] = st.selectbox("商品", list(INVENTORY_SKUS))\n'
        "                st.caption(\n"
        "                    OVERVIEW_FORM_SCOPE_NOTICE\n"
        '                    if kind == "overview"\n'
        "                    else INVENTORY_FORM_SCOPE_NOTICE\n"
        "                )"
    ) in ui

    demo = DEMO.read_text(encoding="utf-8")
    assert OVERVIEW_FORM_SCOPE_NOTICE in demo
    assert INVENTORY_FORM_SCOPE_NOTICE in demo
    assert "不预告取数成功，也不展示库存数值" in demo
    assert "切换任务类型时旧说明不残留，也不触发额外提交" in demo
