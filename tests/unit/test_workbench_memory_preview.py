"""EA-088: read-only memory preview presets in the synthetic workbench."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from test_memory_context_path import QUERY as EA044_QUERY
from test_memory_context_truncation import (
    BELOW_THRESHOLD_DISTRACTORS,
    INTERFERENCE_DISTRACTORS,
    QUERY as EA087_QUERY,
    VALID_FACTS,
)

PRESET_LABEL = "示例问题预设"
DEFAULT_PRESET = "默认示例问题"
INVENTORY_PRESET = "库存补货问题"
REAL_BASE_TIME = datetime(2026, 6, 1, 9, tzinfo=timezone.utc)
DUAL_PRESET_DEFAULT_FACTS = (
    ("fact:warehouse_discrepancy", "仓库盘点差异登记时限是 24 小时", 20),
    ("fact:duty_owner", "仓库值班负责人是张敏", 21),
    ("preference:response_style", "回答风格偏好简洁", 22),
)
INVENTORY_EXPECTED_ORDER = (
    "华东仓库 A100 安全库存和补货周期已同步至看板",
    "华东仓库 A100 安全库存与补货周期同步状态正常",
    "华东仓库 A100 补货周期为 7 天",
    "华东仓库 A100 安全库存为 120 台",
    "华北仓库 A100 补货周期为 15 天",
    "华北仓库 A100 安全库存为 60 台",
    "华南仓库 A100 补货周期为 12 天",
    "华南仓库 A100 安全库存为 80 台",
)
DEFAULT_EXPECTED_ORDER = (
    "仓库盘点差异登记时限是 24 小时",
    "华北仓库 A100 安全库存为 60 台",
    "华南仓库 A100 安全库存为 80 台",
    "华东仓库 A100 安全库存为 120 台",
    "华东仓库 A100 安全库存与补货周期同步状态正常",
    "回答风格偏好简洁",
    "华东仓库 A100 安全库存和补货周期已同步至看板",
    "仓库值班负责人是张敏",
)
DEFAULT_EXPECTED_SCORES = (
    0.4804, 0.3901, 0.3901, 0.3901,
    0.3649, 0.3402, 0.3208, 0.3043,
)
INVENTORY_EXPECTED_SCORES = (
    0.7489, 0.6407, 0.6217, 0.5975,
    0.4553, 0.4553, 0.4553, 0.4553,
)
INVENTORY_NOTIFICATION_CONTENTS = {
    "华东仓库 A100 安全库存和补货周期已同步至看板",
    "华东仓库 A100 安全库存与补货周期同步状态正常",
}
INVENTORY_FACT_CONTENTS = {
    "华东仓库 A100 补货周期为 7 天",
    "华东仓库 A100 安全库存为 120 台",
}
_MISSING = object()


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


def test_memory_preview_rows_show_valid_scores_only_for_matched_items():
    workbench_ui = _ui()
    helpers = _workbench_helpers()
    context_item = helpers["_context_item"]
    semantic_item = helpers["_semantic_item"]

    now = datetime(2026, 6, 2, tzinfo=timezone.utc)
    loaded = {
        "working": [],
        "episodic": [],
        "semantic": [
            semantic_item("hidden-a", "语义甲"),
            semantic_item("hidden-b", "语义乙"),
            semantic_item("hidden-c", "语义丙"),
            semantic_item("hidden-d", "语义丁"),
            semantic_item("hidden-e", "语义戊"),
        ],
    }
    sections = workbench_ui.memory_sections(loaded, current_thread="thread-a", now=now)
    rows = workbench_ui._memory_preview_rows(
        {
            "query": EA044_QUERY,
            "items": [
                context_item("semantic", "hidden-a", "语义甲", score=0.8313),
                context_item("semantic", "hidden-b", "语义乙", score=1),
                context_item("semantic", "hidden-c", "语义丙", score=0),
                context_item("semantic", "hidden-d", "语义丁", score=0.5),
                context_item("semantic", "hidden-d", "内容不一致", score=0.9),
                context_item("semantic", "hidden-e", "语义戊"),
            ],
        },
        loaded, sections, "thread-a", now=now,
    )
    assert [row["position"] for row in rows] == [1, 2, 3, 4, None, 5]
    assert rows[0]["score"] == "0.8313"
    assert rows[1]["score"] == "1.0000"
    assert rows[2]["score"] == "0.0000"
    assert rows[3]["score"] == "0.5000"
    assert "score" not in rows[4]
    assert "score" not in rows[5]
    assert "0.9" not in repr(rows[4])
    assert "do-not-display" not in repr(rows)


@pytest.mark.parametrize(
    "invalid_score",
    [
        _MISSING,
        True,
        False,
        "0.5000",
        "RAW-SCORE-LEAK",
        None,
        float("nan"),
        float("inf"),
        float("-inf"),
        -0.0001,
        1.0001,
        2,
        [0.5],
        {"value": 0.5},
    ],
)
def test_memory_preview_rows_reject_invalid_scores_without_echo(invalid_score):
    workbench_ui = _ui()
    helpers = _workbench_helpers()
    context_item = helpers["_context_item"]
    semantic_item = helpers["_semantic_item"]

    now = datetime(2026, 6, 2, tzinfo=timezone.utc)
    loaded = {
        "working": [],
        "episodic": [],
        "semantic": [semantic_item("hidden-a", "语义甲")],
    }
    sections = workbench_ui.memory_sections(loaded, current_thread="thread-a", now=now)
    item = context_item("semantic", "hidden-a", "语义甲", score=invalid_score)
    if invalid_score is _MISSING:
        item.pop("score")
    rows = workbench_ui._memory_preview_rows(
        {"query": EA044_QUERY, "items": [item]},
        loaded, sections, "thread-a", now=now,
    )
    assert rows == [{
        "tier": "semantic",
        "tier_label": "语义记忆",
        "matched": True,
        "position": 1,
    }]
    if isinstance(invalid_score, str):
        assert invalid_score not in repr(rows)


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


def _card_text(app, tier_label: str, index: int) -> str:
    marker = f"**{tier_label} {index}**"
    blocks = [
        block for block in app.container
        if any(
            str(getattr(markdown, "value", "")).startswith(marker)
            for markdown in getattr(block, "markdown", [])
        )
    ]
    assert len(blocks) == 1, f"expected one card for {marker}, got {len(blocks)}"
    chunks = []
    for attribute in ("caption", "markdown", "text", "warning", "info", "error", "json"):
        for element in getattr(blocks[0], attribute, []):
            value = getattr(element, "value", None)
            if value is not None:
                chunks.append(str(value))
    return "\n".join(chunks)


def test_apptest_memory_preview_limit_caption_for_short_and_empty_states(monkeypatch):
    workbench_ui = _ui()
    helpers = _workbench_helpers()
    ANALYST_TOKEN = helpers["ANALYST_TOKEN"]
    FakeWorkbenchAPI = helpers["FakeWorkbenchAPI"]
    _all_text = helpers["_all_text"]
    _click = helpers["_click"]
    _context_item = helpers["_context_item"]
    _enter_token = helpers["_enter_token"]
    _open_app = helpers["_open_app"]
    _semantic_item = helpers["_semantic_item"]

    loaded = {
        "working": [],
        "episodic": [],
        "semantic": [
            _semantic_item("hidden-a", "语义甲"),
            _semantic_item("hidden-b", "语义乙"),
        ],
    }
    fake = FakeWorkbenchAPI(
        threads_enabled=True,
        memories={ANALYST_TOKEN: loaded},
        contexts={ANALYST_TOKEN: {
            "query": EA044_QUERY,
            "items": [_context_item("semantic", "hidden-a", "语义甲")],
        }},
    )
    app = _open_app(monkeypatch, fake)
    _enter_token(app, ANALYST_TOKEN)
    _click(app, "加载记忆")
    _click(app, workbench_ui.MEMORY_PREVIEW_BUTTON)
    assert not app.exception and not app.error
    text = _all_text(app)
    assert "服务实际返回 1 条（按返回顺序展示）。" in text
    assert "本次预览请求上限为 limit=8 条；当前返回 1 条。" in text
    assert "本次返回已达到" not in text
    assert "已截断" not in text and "已发生截断" not in text

    fake.contexts[ANALYST_TOKEN] = {"query": EA044_QUERY, "items": []}
    _click(app, workbench_ui.MEMORY_PREVIEW_BUTTON)
    assert not app.exception and not app.error
    text = _all_text(app)
    assert "服务实际返回 0 条（按返回顺序展示）。" in text
    assert "本次预览请求上限为 limit=8 条；当前返回 0 条。" in text
    assert "本次示例问题未召回记忆。" in text
    assert "已截断" not in text and "已发生截断" not in text


def test_apptest_memory_preview_rejects_over_limit_response_without_links(monkeypatch):
    workbench_ui = _ui()
    helpers = _workbench_helpers()
    ANALYST_TOKEN = helpers["ANALYST_TOKEN"]
    FakeWorkbenchAPI = helpers["FakeWorkbenchAPI"]
    _all_text = helpers["_all_text"]
    _click = helpers["_click"]
    _context_item = helpers["_context_item"]
    _enter_token = helpers["_enter_token"]
    _open_app = helpers["_open_app"]
    _semantic_item = helpers["_semantic_item"]

    loaded = {
        "working": [],
        "episodic": [],
        "semantic": [
            _semantic_item(f"hidden-{index}", f"语义 {index}")
            for index in range(1, 10)
        ],
    }
    over_limit_items = [
        _context_item("semantic", f"hidden-{index}", f"语义 {index}", score=0.5)
        for index in range(1, 10)
    ]
    assert len(over_limit_items) == 9
    fake = FakeWorkbenchAPI(
        threads_enabled=True,
        memories={ANALYST_TOKEN: loaded},
        contexts={ANALYST_TOKEN: {
            "query": EA044_QUERY,
            "items": over_limit_items,
        }},
    )
    app = _open_app(monkeypatch, fake)
    _enter_token(app, ANALYST_TOKEN)
    _click(app, "加载记忆")
    _click(app, workbench_ui.MEMORY_PREVIEW_BUTTON)
    assert not app.exception and not app.error
    assert len(fake.context_requests) == 1
    text = _all_text(app)
    assert "召回预览数据未知。" in text
    assert "服务实际返回" not in text
    assert "对应已加载列表" not in text
    assert "本次示例召回" not in text
    assert "返回项关联" not in text
    assert "已关联" not in text
    assert "词面相关分" not in text
    assert "0.5000" not in text


def test_apptest_memory_preview_shows_returned_scores_in_order_and_clears(monkeypatch):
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

    loaded = {
        "working": [],
        "episodic": [],
        "semantic": [
            _semantic_item("hidden-a", "语义甲"),
            _semantic_item("hidden-b", "语义乙"),
            _semantic_item("hidden-c", "语义丙"),
            _semantic_item("hidden-d", "语义丁"),
        ],
    }
    default_items = [
        _context_item("semantic", "hidden-a", "语义甲", score=0.1234),
        _context_item("semantic", "hidden-b", "语义乙", score=0.9876),
        _context_item("semantic", "hidden-c", "语义丙", score=0),
        _context_item("semantic", "hidden-d", "语义丁", score="RAW-SCORE-LEAK"),
        _context_item("semantic", "hidden-missing", "未匹配", score=0.5555),
    ]
    fake = FakeWorkbenchAPI(
        threads_enabled=True,
        memories={ANALYST_TOKEN: loaded},
        contexts={ANALYST_TOKEN: lambda params: {
            "query": params.get("query"),
            "items": default_items if params.get("query") == EA044_QUERY else [],
        }},
    )
    app = _open_app(monkeypatch, fake)
    _enter_token(app, ANALYST_TOKEN)
    _click(app, "加载记忆")
    _click(app, workbench_ui.MEMORY_PREVIEW_BUTTON)
    assert not app.exception and not app.error
    assert len(fake.context_requests) == 1

    text = _all_text(app)
    expected_lines = [
        "第 1 条 · 语义记忆 · 对应已加载列表第 1 条 · 词面相关分 0.1234",
        "第 2 条 · 语义记忆 · 对应已加载列表第 2 条 · 词面相关分 0.9876",
        "第 3 条 · 语义记忆 · 对应已加载列表第 3 条 · 词面相关分 0.0000",
        "第 4 条 · 语义记忆 · 对应已加载列表第 4 条",
        "第 5 条 · 语义记忆 · 未关联",
    ]
    line_positions = [text.index(line) for line in expected_lines]
    assert line_positions == sorted(line_positions)
    assert workbench_ui.MEMORY_PREVIEW_SCORE_NOTE in text
    assert "RAW-SCORE-LEAK" not in text
    assert "0.5555" not in text
    assert "第 4 条 · 语义记忆 · 对应已加载列表第 4 条 · 词面相关分" not in text
    assert "第 5 条 · 语义记忆 · 未关联 · 词面相关分" not in text

    app.run()
    app.run()
    assert len(fake.context_requests) == 1
    text = _all_text(app)
    assert all(line in text for line in expected_lines)

    _preset_box(app).select(INVENTORY_PRESET).run()
    assert not app.exception and not app.error
    assert len(fake.context_requests) == 1
    text = _all_text(app)
    assert "服务实际返回" not in text
    assert "词面相关分" not in text
    assert workbench_ui.MEMORY_PREVIEW_SCORE_NOTE not in text

    app.run()
    assert "词面相关分" not in _all_text(app)

    _preset_box(app).select(DEFAULT_PRESET).run()
    assert not app.exception and not app.error
    assert len(fake.context_requests) == 1
    assert "词面相关分" not in _all_text(app)

    _click(app, workbench_ui.MEMORY_PREVIEW_BUTTON)
    assert not app.exception and not app.error
    assert len(fake.context_requests) == 2
    assert fake.context_requests[-1]["params"] == {
        "query": EA044_QUERY, "thread_id": "thread-a", "limit": 8,
    }
    text = _all_text(app)
    assert all(line in text for line in expected_lines)

    _assert_no_memory_writes(fake)
    assert not any(
        method != "GET" and (
            path.startswith("/agent/memories")
            or path.startswith("/agent/tasks")
            or "/runs" in path
        )
        for method, path in fake.requests
    )


def test_apptest_memory_preview_hides_invalid_scores_without_echo(monkeypatch):
    workbench_ui = _ui()
    helpers = _workbench_helpers()
    ANALYST_TOKEN = helpers["ANALYST_TOKEN"]
    FakeWorkbenchAPI = helpers["FakeWorkbenchAPI"]
    _all_text = helpers["_all_text"]
    _click = helpers["_click"]
    _context_item = helpers["_context_item"]
    _enter_token = helpers["_enter_token"]
    _open_app = helpers["_open_app"]
    _semantic_item = helpers["_semantic_item"]

    invalid_scores = [
        _MISSING, True, False, "RAW-SCORE-LEAK",
        "0.5000", None, -0.1, 1.5,
    ]
    loaded = {
        "working": [],
        "episodic": [],
        "semantic": [
            _semantic_item(f"hidden-{index}", f"语义 {index}")
            for index in range(1, len(invalid_scores) + 1)
        ],
    }
    items = []
    for index, score in enumerate(invalid_scores, start=1):
        item = _context_item("semantic", f"hidden-{index}", f"语义 {index}", score=score)
        if score is _MISSING:
            item.pop("score")
        items.append(item)
    fake = FakeWorkbenchAPI(
        threads_enabled=True,
        memories={ANALYST_TOKEN: loaded},
        contexts={ANALYST_TOKEN: {"query": EA044_QUERY, "items": items}},
    )
    app = _open_app(monkeypatch, fake)
    _enter_token(app, ANALYST_TOKEN)
    _click(app, "加载记忆")
    _click(app, workbench_ui.MEMORY_PREVIEW_BUTTON)
    assert not app.exception and not app.error
    text = _all_text(app)
    for index in range(1, len(invalid_scores) + 1):
        assert (
            f"第 {index} 条 · 语义记忆 · 对应已加载列表第 {index} 条" in text
        )
    assert "词面相关分" not in text
    assert workbench_ui.MEMORY_PREVIEW_SCORE_NOTE not in text
    assert "RAW-SCORE-LEAK" not in text
    assert "0.5000" not in text
    assert "-0.1000" not in text
    assert "1.5000" not in text


def _seed_dual_preset_memories(client, token: str) -> None:
    from test_memory_context_path import _seed

    records = (
        *VALID_FACTS,
        *INTERFERENCE_DISTRACTORS,
        *BELOW_THRESHOLD_DISTRACTORS,
    )
    for record in records:
        response = _seed(
            client,
            token,
            thread_id=f"ea089_seed_{record.record_id}",
            run_id=f"run_{record.record_id}",
            messages=[{"role": "user", "content": "保存设置。"}],
            occurred_at=(
                REAL_BASE_TIME + timedelta(days=record.day - 1)
            ).isoformat(),
            facts=[{
                "kind": "fact",
                "fact_key": record.fact_key,
                "content": record.content,
                "confidence": 0.9,
            }],
        )
        assert len(response["semantic"]) == 1
    for fact_key, content, day in DUAL_PRESET_DEFAULT_FACTS:
        response = _seed(
            client,
            token,
            thread_id=f"ea089_seed_{fact_key}",
            run_id=f"run_{fact_key}",
            messages=[{"role": "user", "content": "保存设置。"}],
            occurred_at=(REAL_BASE_TIME + timedelta(days=day - 1)).isoformat(),
            facts=[{
                "kind": "fact",
                "fact_key": fact_key,
                "content": content,
                "confidence": 0.9,
            }],
        )
        assert len(response["semantic"]) == 1


def _loaded_positions(client, token: str, thread_id: str) -> dict:
    from test_memory_context_path import _auth

    response = client.get(
        "/agent/memories",
        headers=_auth(token),
        params={"include_inactive": "true", "thread_id": thread_id},
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    positions = {}
    for tier in ("working", "episodic", "semantic"):
        for index, item in enumerate(payload[tier], start=1):
            positions[(tier, item["memory_id"])] = index
    return payload, positions


def _expected_preview_lines(workbench_ui, items: list[dict], positions: dict) -> list[str]:
    return [
        f"第 {index} 条 · {workbench_ui.MEMORY_TIERS[item['tier']]} · "
        f"对应已加载列表第 {positions[(item['tier'], item['memory_id'])]} 条"
        for index, item in enumerate(items, start=1)
    ]


def _assert_preview_matches_api(app, workbench_ui, _all_text, items, positions) -> str:
    text = _all_text(app)
    expected_lines = _expected_preview_lines(workbench_ui, items, positions)
    line_positions = [text.index(line) for line in expected_lines]
    assert line_positions == sorted(line_positions)
    assert f"服务实际返回 {len(items)} 条（按返回顺序展示）。" in text
    assert f"返回项关联：已关联 {len(items)} 条，未关联 0 条。" in text
    for index, item in enumerate(items, start=1):
        position = positions[(item["tier"], item["memory_id"])]
        card = _card_text(app, workbench_ui.MEMORY_TIERS[item["tier"]], position)
        assert f"本次示例召回第 {index} 条" in card
    return text


def _assert_preview_scores(
    app, workbench_ui, _all_text, items, positions, expected_scores,
) -> str:
    text = _all_text(app)
    scores = [item["score"] for item in items]
    assert scores == pytest.approx(list(expected_scores))
    assert scores == sorted(scores, reverse=True)
    lines = []
    for index, (item, expected) in enumerate(zip(items, expected_scores), start=1):
        score = item["score"]
        assert isinstance(score, (int, float)) and not isinstance(score, bool)
        assert f"{score:.4f}" == f"{expected:.4f}"
        lines.append(
            f"第 {index} 条 · {workbench_ui.MEMORY_TIERS[item['tier']]} · "
            f"对应已加载列表第 {positions[(item['tier'], item['memory_id'])]} 条 · "
            f"词面相关分 {score:.4f}"
        )
    line_positions = [text.index(line) for line in lines]
    assert line_positions == sorted(line_positions)
    assert workbench_ui.MEMORY_PREVIEW_SCORE_NOTE in text
    return text


def _hidden_context_values(items: list[dict], loaded_payload: dict) -> set[str]:
    hidden = set()
    for item in items:
        for key in (
            "memory_id", "source", "source_session", "run_id", "fact_key",
            "supersedes", "superseded_by",
        ):
            value = item.get(key)
            if isinstance(value, str) and value:
                hidden.add(value)
    for tier in ("working", "episodic", "semantic"):
        for item in loaded_payload.get(tier, []):
            for key in ("memory_id", "source", "source_session", "run_id", "fact_key"):
                value = item.get(key)
                if isinstance(value, str) and value:
                    hidden.add(value)
    return hidden


@pytest.fixture
def real_route_harness(monkeypatch, tmp_path):
    pytest.importorskip("streamlit")
    pytest.importorskip("langgraph.graph")
    import httpx
    from fastapi.testclient import TestClient

    import enterprise_rag.api.main as main_module
    from enterprise_rag.apps.enterprise_agent.memory import SQLiteMemoryStore
    from test_workbench_api import WorkbenchHarness, _FakeRedisFactory

    monkeypatch.setattr(main_module, "Redis", _FakeRedisFactory)
    harness = WorkbenchHarness(monkeypatch)
    harness.memory_store.close()
    harness.memory_store = SQLiteMemoryStore(tmp_path / "ea089_preview.sqlite3")
    app = harness.build_app()
    with TestClient(app) as client:
        harness.client = client
        original = httpx.Client.request
        monkeypatch.setattr(httpx.Client, "request", harness.redirect(original))
        try:
            yield harness
        finally:
            harness.memory_store.close()


def test_apptest_memory_preview_real_route_dual_presets_order_links_and_isolation(
    real_route_harness,
):
    h = real_route_harness
    workbench_ui = _ui()
    helpers = _workbench_helpers()
    _all_text = helpers["_all_text"]
    _click = helpers["_click"]
    from test_memory_context_path import _auth, _create_thread
    from test_workbench_api import (
        ANALYST_TOKEN as REAL_ANALYST_TOKEN,
        VIEWER_TOKEN as REAL_VIEWER_TOKEN,
    )

    client = h.client
    thread_a = _create_thread(client, REAL_ANALYST_TOKEN)
    thread_b = _create_thread(client, REAL_ANALYST_TOKEN)
    _seed_dual_preset_memories(client, REAL_ANALYST_TOKEN)

    def api_context(thread_id: str, query: str) -> list[dict]:
        response = client.get(
            "/agent/memories/context",
            headers=_auth(REAL_ANALYST_TOKEN),
            params={"query": query, "thread_id": thread_id, "limit": 8},
        )
        assert response.status_code == 200, response.text
        return response.json()["items"]

    inventory_items = api_context(thread_a, EA087_QUERY)
    default_items = api_context(thread_a, EA044_QUERY)
    assert [item["content"] for item in inventory_items] == list(INVENTORY_EXPECTED_ORDER)
    assert [item["content"] for item in default_items] == list(DEFAULT_EXPECTED_ORDER)
    default_scores = [item["score"] for item in default_items]
    inventory_scores = [item["score"] for item in inventory_items]
    assert default_scores == pytest.approx(list(DEFAULT_EXPECTED_SCORES))
    assert inventory_scores == pytest.approx(list(INVENTORY_EXPECTED_SCORES))
    assert default_scores == sorted(default_scores, reverse=True)
    assert inventory_scores == sorted(inventory_scores, reverse=True)
    notification_scores = [
        item["score"] for item in inventory_items
        if item["content"] in INVENTORY_NOTIFICATION_CONTENTS
    ]
    fact_scores = [
        item["score"] for item in inventory_items
        if item["content"] in INVENTORY_FACT_CONTENTS
    ]
    assert len(notification_scores) == 2
    assert len(fact_scores) == 2
    assert min(notification_scores) > max(fact_scores)
    assert [item["memory_id"] for item in inventory_items] != [
        item["memory_id"] for item in default_items
    ]
    loaded_payload, positions_a = _loaded_positions(client, REAL_ANALYST_TOKEN, thread_a)
    _, positions_b = _loaded_positions(client, REAL_ANALYST_TOKEN, thread_b)
    assert positions_a == positions_b
    hidden_values = _hidden_context_values(inventory_items + default_items, loaded_payload)

    app = h.open_app()
    app.text_input[0].input(REAL_ANALYST_TOKEN).run()
    assert not app.exception and not app.error
    next(box for box in app.selectbox if box.label == "当前会话").select(thread_a).run()
    assert not app.exception and not app.error
    assert h.requests("GET", "/agent/memories/context") == []

    _click(app, "加载记忆")
    assert h.requests("GET", "/agent/memories/context") == []
    assert len(h.requests("GET", "/agent/memories")) == 1
    assert _preset_box(app).value == DEFAULT_PRESET
    assert f"示例问题：{EA044_QUERY}" in _all_text(app)
    _click(app, workbench_ui.MEMORY_PREVIEW_BUTTON)
    assert not app.exception and not app.error
    context_requests = h.requests("GET", "/agent/memories/context")
    assert len(context_requests) == 1
    assert context_requests[-1]["params"] == {
        "query": EA044_QUERY, "thread_id": thread_a, "limit": 8,
    }
    text = _assert_preview_matches_api(
        app, workbench_ui, _all_text, default_items, positions_a,
    )
    _assert_preview_scores(
        app, workbench_ui, _all_text, default_items, positions_a,
        DEFAULT_EXPECTED_SCORES,
    )
    assert "本次返回已达到 limit=8 条上限；仅凭返回条数无法确认是否发生截断。" in text
    assert "已截断" not in text and "已发生截断" not in text
    assert REAL_ANALYST_TOKEN not in text
    for hidden in hidden_values:
        assert hidden not in text

    app.run()
    app.run()
    assert len(h.requests("GET", "/agent/memories/context")) == 1
    assert len(h.requests("GET", "/agent/memories")) == 1
    assert "词面相关分 0.4804" in _all_text(app)

    _preset_box(app).select(INVENTORY_PRESET).run()
    assert not app.exception and not app.error
    assert len(h.requests("GET", "/agent/memories/context")) == 1
    text = _all_text(app)
    assert f"示例问题：{EA087_QUERY}" in text
    assert "服务实际返回" not in text
    assert "对应已加载列表" not in text
    assert "本次示例召回" not in text
    assert "词面相关分" not in text

    _click(app, workbench_ui.MEMORY_PREVIEW_BUTTON)
    assert not app.exception and not app.error
    context_requests = h.requests("GET", "/agent/memories/context")
    assert len(context_requests) == 2
    assert context_requests[-1]["params"] == {
        "query": EA087_QUERY, "thread_id": thread_a, "limit": 8,
    }
    text = _assert_preview_matches_api(
        app, workbench_ui, _all_text, inventory_items, positions_a,
    )
    _assert_preview_scores(
        app, workbench_ui, _all_text, inventory_items, positions_a,
        INVENTORY_EXPECTED_SCORES,
    )
    assert "本次返回已达到 limit=8 条上限；仅凭返回条数无法确认是否发生截断。" in text
    assert "已截断" not in text and "已发生截断" not in text
    assert "第 1 条 · 语义记忆 · 对应已加载列表第 3 条" not in text

    _preset_box(app).select(DEFAULT_PRESET).run()
    assert not app.exception and not app.error
    assert len(h.requests("GET", "/agent/memories/context")) == 2
    text = _all_text(app)
    assert f"示例问题：{EA044_QUERY}" in text
    assert "服务实际返回" not in text
    assert "本次示例召回" not in text
    assert "词面相关分" not in text

    _click(app, workbench_ui.MEMORY_PREVIEW_BUTTON)
    assert not app.exception and not app.error
    assert len(h.requests("GET", "/agent/memories/context")) == 3
    _assert_preview_matches_api(
        app, workbench_ui, _all_text, default_items, positions_a,
    )
    _assert_preview_scores(
        app, workbench_ui, _all_text, default_items, positions_a,
        DEFAULT_EXPECTED_SCORES,
    )

    next(box for box in app.selectbox if box.label == "当前会话").select(thread_b).run()
    assert not app.exception and not app.error
    assert len(h.requests("GET", "/agent/memories/context")) == 3
    text = _all_text(app)
    assert "服务实际返回" not in text
    assert "本次示例召回" not in text
    assert "词面相关分" not in text
    assert "加载记忆" in [button.label for button in app.button]
    _click(app, "加载记忆")
    assert len(h.requests("GET", "/agent/memories/context")) == 3
    _click(app, workbench_ui.MEMORY_PREVIEW_BUTTON)
    assert not app.exception and not app.error
    context_requests = h.requests("GET", "/agent/memories/context")
    assert len(context_requests) == 4
    assert context_requests[-1]["params"] == {
        "query": EA044_QUERY, "thread_id": thread_b, "limit": 8,
    }
    _assert_preview_matches_api(
        app, workbench_ui, _all_text, default_items, positions_b,
    )
    _assert_preview_scores(
        app, workbench_ui, _all_text, default_items, positions_b,
        DEFAULT_EXPECTED_SCORES,
    )

    next(box for box in app.selectbox if box.label == "当前会话").select(thread_a).run()
    assert not app.exception and not app.error
    assert len(h.requests("GET", "/agent/memories/context")) == 4
    text = _all_text(app)
    assert "服务实际返回" not in text
    assert "词面相关分" not in text
    _click(app, "加载记忆")
    _click(app, workbench_ui.MEMORY_PREVIEW_BUTTON)
    assert len(h.requests("GET", "/agent/memories/context")) == 5
    assert h.requests("GET", "/agent/memories/context")[-1]["params"] == {
        "query": EA044_QUERY, "thread_id": thread_a, "limit": 8,
    }
    _assert_preview_scores(
        app, workbench_ui, _all_text, default_items, positions_a,
        DEFAULT_EXPECTED_SCORES,
    )

    app.text_input[0].input(REAL_VIEWER_TOKEN).run()
    assert not app.exception and not app.error
    assert len(h.requests("GET", "/agent/memories/context")) == 5
    assert workbench_ui.MEMORY_PREVIEW_BUTTON not in [
        button.label for button in app.button
    ]
    text = _all_text(app)
    assert "服务实际返回" not in text
    assert "本次示例召回" not in text
    assert "词面相关分" not in text
    _click(app, "加载记忆")
    assert len(h.requests("GET", "/agent/memories/context")) == 5
    assert workbench_ui.MEMORY_PREVIEW_BUTTON not in [
        button.label for button in app.button
    ]

    app.text_input[0].input(REAL_ANALYST_TOKEN).run()
    assert not app.exception and not app.error
    assert len(h.requests("GET", "/agent/memories/context")) == 5
    text = _all_text(app)
    assert "服务实际返回" not in text
    assert "词面相关分" not in text
    next(box for box in app.selectbox if box.label == "当前会话").select(thread_a).run()
    _click(app, "加载记忆")
    _click(app, workbench_ui.MEMORY_PREVIEW_BUTTON)
    assert len(h.requests("GET", "/agent/memories/context")) == 6
    _assert_preview_matches_api(
        app, workbench_ui, _all_text, default_items, positions_a,
    )
    _assert_preview_scores(
        app, workbench_ui, _all_text, default_items, positions_a,
        DEFAULT_EXPECTED_SCORES,
    )

    memory_gets_before_refresh = len(h.requests("GET", "/agent/memories"))
    _click(app, "刷新记忆")
    assert not app.exception and not app.error
    assert len(h.requests("GET", "/agent/memories")) == memory_gets_before_refresh + 1
    assert len(h.requests("GET", "/agent/memories/context")) == 6
    text = _all_text(app)
    assert "服务实际返回" not in text
    assert "词面相关分" not in text
    assert workbench_ui.MEMORY_PREVIEW_SCORE_NOTE not in text

    assert h.planner.calls == []
    assert h.tools.calls == []
    assert all(entry["method"] == "GET" for entry in h.http_log)
    assert not any(
        entry["path"].startswith("/agent/tasks") or "/runs" in entry["path"]
        for entry in h.http_log
        if entry["method"] != "GET"
    )
