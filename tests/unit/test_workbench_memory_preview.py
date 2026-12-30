"""EA-088: read-only memory preview presets in the synthetic workbench."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from test_memory_context_path import QUERY as EA044_QUERY
from test_memory_context_truncation import QUERY as EA087_QUERY

PRESET_LABEL = "示例问题预设"
DEFAULT_PRESET = "默认示例问题"
INVENTORY_PRESET = "库存补货问题"


def _ui():
    pytest.importorskip("streamlit")
    from enterprise_rag.apps.enterprise_agent import ui as workbench_ui

    return workbench_ui


def _workbench_helpers():
    pytest.importorskip("streamlit")
    from test_workbench_memory import (
        ANALYST_TOKEN,
        FakeWorkbenchAPI,
        _all_text,
        _assert_no_memory_writes,
        _click,
        _context_item,
        _enter_token,
        _open_app,
        _semantic_item,
    )

    return {
        "ANALYST_TOKEN": ANALYST_TOKEN,
        "FakeWorkbenchAPI": FakeWorkbenchAPI,
        "_all_text": _all_text,
        "_assert_no_memory_writes": _assert_no_memory_writes,
        "_click": _click,
        "_context_item": _context_item,
        "_enter_token": _enter_token,
        "_open_app": _open_app,
        "_semantic_item": _semantic_item,
    }


def _preset_box(app):
    return next(box for box in app.selectbox if box.label == PRESET_LABEL)


def _loaded_payload(semantic_item) -> dict:
    semantic = [
        semantic_item(
            "hidden-stock", "华东仓库 A100 安全库存为 120 台",
            fact_key="fact:safety_stock",
        ),
        semantic_item(
            "hidden-cycle", "华东仓库 A100 补货周期为 7 天",
            fact_key="fact:replenishment_cycle",
        ),
        semantic_item(
            "hidden-policy", "仓库盘点差异登记时限为 24 小时",
            fact_key="fact:policy_deadline",
        ),
    ]
    for index in range(1, 9):
        semantic.append(
            semantic_item(
                f"hidden-extra-{index}", f"合成库存记录 {index}",
                fact_key=f"fact:extra_{index}",
            )
        )
    return {"working": [], "episodic": [], "semantic": semantic}


def _context_items_for(context_item, query: str) -> list[dict]:
    if query == EA087_QUERY:
        return [
            context_item(
                "semantic", "hidden-stock", "华东仓库 A100 安全库存为 120 台",
            ),
            context_item(
                "semantic", "hidden-cycle", "华东仓库 A100 补货周期为 7 天",
            ),
        ]
    if query == EA044_QUERY:
        return [
            context_item(
                "semantic", "hidden-policy", "仓库盘点差异登记时限为 24 小时",
            ),
        ]
    return []


def test_memory_preview_presets_keep_default_and_add_ea087_inventory_query():
    workbench_ui = _ui()
    assert workbench_ui.MEMORY_PREVIEW_QUERY == EA044_QUERY
    assert workbench_ui.MEMORY_PREVIEW_INVENTORY_QUERY == EA087_QUERY
    assert EA087_QUERY != EA044_QUERY
    assert list(workbench_ui.MEMORY_PREVIEW_PRESETS.items()) == [
        (DEFAULT_PRESET, EA044_QUERY),
        (INVENTORY_PRESET, EA087_QUERY),
    ]
    assert workbench_ui.MEMORY_PREVIEW_LIMIT == 8
    assert workbench_ui.MEMORY_PREVIEW_BUTTON == "预览示例问题的记忆召回"


def test_memory_preview_rows_accept_only_selected_preset_query():
    workbench_ui = _ui()
    helpers = _workbench_helpers()
    context_item = helpers["_context_item"]
    semantic_item = helpers["_semantic_item"]

    now = datetime(2026, 6, 2, tzinfo=timezone.utc)
    loaded = _loaded_payload(semantic_item)
    sections = workbench_ui.memory_sections(loaded, current_thread="thread-a", now=now)
    inventory_payload = {
        "query": EA087_QUERY,
        "items": _context_items_for(context_item, EA087_QUERY),
    }
    default_payload = {
        "query": EA044_QUERY,
        "items": _context_items_for(context_item, EA044_QUERY),
    }

    inventory_rows = workbench_ui._memory_preview_rows(
        inventory_payload, loaded, sections, "thread-a",
        now=now, query=EA087_QUERY,
    )
    assert inventory_rows is not None
    assert [row["matched"] for row in inventory_rows] == [True, True]

    assert workbench_ui._memory_preview_rows(
        inventory_payload, loaded, sections, "thread-a",
        now=now, query=EA044_QUERY,
    ) is None
    assert workbench_ui._memory_preview_rows(
        default_payload, loaded, sections, "thread-a",
        now=now, query=EA087_QUERY,
    ) is None
    assert workbench_ui._memory_preview_rows(
        inventory_payload, loaded, sections, "thread-a",
        now=now, query="自由输入查询",
    ) is None
    assert workbench_ui._memory_preview_rows(
        default_payload, loaded, sections, "thread-a", now=now,
    ) is not None


def test_apptest_memory_preview_presets_switch_clear_and_refuse_mismatch(monkeypatch):
    workbench_ui = _ui()
    helpers = _workbench_helpers()
    ANALYST_TOKEN = helpers["ANALYST_TOKEN"]
    FakeWorkbenchAPI = helpers["FakeWorkbenchAPI"]
    _all_text = helpers["_all_text"]
    _assert_no_memory_writes = helpers["_assert_no_memory_writes"]
    _click = helpers["_click"]
    _context_item = helpers["_context_item"]
    _enter_token = helpers["_enter_token"]
    _open_app = helpers["_open_app"]
    _semantic_item = helpers["_semantic_item"]

    loaded = _loaded_payload(_semantic_item)
    full_items = [
        _context_item("semantic", f"hidden-extra-{index}", f"合成库存记录 {index}")
        for index in range(1, 9)
    ]

    def context_for(params):
        query = params.get("query")
        return {"query": query, "items": _context_items_for(_context_item, query)}

    fake = FakeWorkbenchAPI(
        threads_enabled=True,
        memories={ANALYST_TOKEN: loaded},
        contexts={ANALYST_TOKEN: context_for},
    )
    app = _open_app(monkeypatch, fake)
    _enter_token(app, ANALYST_TOKEN)
    assert not app.exception and not app.error
    assert fake.context_requests == []
    assert not any("示例问题" in (box.label or "") for box in app.text_input)

    _click(app, "加载记忆")
    assert not app.exception and not app.error
    assert fake.context_requests == []
    assert _preset_box(app).options == [DEFAULT_PRESET, INVENTORY_PRESET]
    assert _preset_box(app).value == DEFAULT_PRESET
    assert f"示例问题：{EA044_QUERY}" in _all_text(app)

    _click(app, workbench_ui.MEMORY_PREVIEW_BUTTON)
    assert not app.exception and not app.error
    assert fake.context_requests == [{
        "token": ANALYST_TOKEN,
        "params": {"query": EA044_QUERY, "thread_id": "thread-a", "limit": 8},
    }]
    text = _all_text(app)
    assert "服务实际返回 1 条（按返回顺序展示）。" in text
    assert "第 1 条 · 语义记忆 · 对应已加载列表第 3 条" in text

    _preset_box(app).select(INVENTORY_PRESET).run()
    assert not app.exception and not app.error
    assert len(fake.context_requests) == 1
    text = _all_text(app)
    assert "服务实际返回" not in text
    assert f"示例问题：{EA087_QUERY}" in text

    _click(app, workbench_ui.MEMORY_PREVIEW_BUTTON)
    assert not app.exception and not app.error
    assert fake.context_requests[-1] == {
        "token": ANALYST_TOKEN,
        "params": {"query": EA087_QUERY, "thread_id": "thread-a", "limit": 8},
    }
    text = _all_text(app)
    assert "服务实际返回 2 条（按返回顺序展示）。" in text
    assert "第 1 条 · 语义记忆 · 对应已加载列表第 1 条" in text
    assert "第 2 条 · 语义记忆 · 对应已加载列表第 2 条" in text

    fake.contexts[ANALYST_TOKEN] = {
        "query": EA044_QUERY,
        "items": _context_items_for(_context_item, EA087_QUERY),
    }
    _click(app, workbench_ui.MEMORY_PREVIEW_BUTTON)
    assert not app.exception and not app.error
    text = _all_text(app)
    assert "召回预览数据未知。" in text
    assert "服务实际返回" not in text
    assert "本次示例召回" not in text

    fake.contexts[ANALYST_TOKEN] = {"query": EA087_QUERY, "items": full_items}
    _click(app, workbench_ui.MEMORY_PREVIEW_BUTTON)
    assert not app.exception and not app.error
    text = _all_text(app)
    assert "服务实际返回 8 条（按返回顺序展示）。" in text
    assert "本次返回已达到 limit=8 条上限；仅凭返回条数无法确认是否发生截断。" in text
    assert "已发生截断" not in text
    assert "已截断" not in text

    _preset_box(app).select(DEFAULT_PRESET).run()
    assert not app.exception and not app.error
    assert "服务实际返回" not in _all_text(app)
    assert f"示例问题：{EA044_QUERY}" in _all_text(app)

    _assert_no_memory_writes(fake)
    assert not any(
        method != "GET" and (
            path.startswith("/agent/memories")
            or path.startswith("/agent/tasks")
            or "/runs" in path
        )
        for method, path in fake.requests
    )
